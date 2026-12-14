//! Non-evaluating Excel expression parser. Borrow spellings so quoted strings,
//! anchors, sheet names and user-defined function names survive conversion.
use crate::ast::{Expr, Failure};
use office_core::{OfficeError, ParseLimits, Result, check_limit, parse_cell_range};

enum Error {
    Invalid,
    Unsupported,
    Limit(OfficeError),
}
use Error::{Invalid, Unsupported};
type Parsed<T> = std::result::Result<T, Error>;

struct Parser<'a, 'l> {
    rest: &'a str,
    limits: &'l ParseLimits,
    count: usize,
}

pub(crate) fn read<'a>(
    input: &'a str,
    limits: &ParseLimits,
) -> Result<std::result::Result<Expr<'a>, Failure>> {
    check_limit(input.len(), limits.max_math_bytes, "math bytes")?;
    let text = input.trim();
    let mut p = Parser {
        rest: text.strip_prefix('=').unwrap_or(text),
        limits,
        count: 0,
    };
    match p.expression(0, 1, true) {
        Ok((tree, _)) if p.rest.trim().is_empty() => Ok(Ok(tree)),
        Err(Error::Limit(e)) => Err(e),
        Err(Invalid) => Ok(Err(Failure::Invalid)),
        _ => Ok(Err(Failure::Unsupported)),
    }
}

impl<'a> Parser<'a, '_> {
    fn charge(&mut self, depth: usize) -> Parsed<()> {
        self.count += 1;
        check_limit(depth, self.limits.max_math_depth, "math depth").map_err(Error::Limit)?;
        check_limit(self.count, self.limits.max_math_nodes, "math nodes").map_err(Error::Limit)
    }

    fn consume(&mut self, token: &str) -> bool {
        if let Some(tail) = self.rest.strip_prefix(token) {
            self.rest = tail;
            true
        } else {
            false
        }
    }

    fn quoted(&mut self, quote: char) -> Parsed<()> {
        self.rest = &self.rest[1..];
        loop {
            let (_, tail) = self.rest.split_once(quote).ok_or(Invalid)?;
            if let Some(after) = tail.strip_prefix(quote) {
                self.rest = after;
            } else {
                self.rest = tail;
                return Ok(());
            }
        }
    }

    fn number(&mut self) -> Parsed<Expr<'a>> {
        let initial = self.rest;
        self.rest = self.rest.trim_start_matches(|c: char| c.is_ascii_digit());
        if self.consume(".") {
            self.rest = self.rest.trim_start_matches(|c: char| c.is_ascii_digit());
        }
        if self.consume("e") || self.consume("E") {
            if !self.consume("+") {
                self.consume("-");
            }
            let before = self.rest.len();
            self.rest = self.rest.trim_start_matches(|c: char| c.is_ascii_digit());
            if self.rest.len() == before {
                return Err(Invalid);
            }
        }
        let n = &initial[..initial.len() - self.rest.len()];
        if n == "." {
            return Err(Invalid);
        }
        Ok(Expr::Atom(n))
    }

    fn name(&mut self) -> Parsed<&'a str> {
        let raw = self.rest;
        self.rest = self.rest.trim_start_matches(|c: char| {
            c.is_alphanumeric() || matches!(c, '_' | '.' | '$' | '\\')
        });
        if raw.len() == self.rest.len() {
            return Err(Unsupported);
        }
        Ok(&raw[..raw.len() - self.rest.len()])
    }

    fn brackets(&mut self, depth: usize) -> Parsed<()> {
        let mut level = 0;
        let mut escaped = false;
        for (i, c) in self.rest.char_indices() {
            if escaped {
                escaped = false;
                continue;
            }
            match c {
                '\'' => escaped = true,
                '[' => {
                    level += 1;
                    check_limit(
                        level + depth - 1,
                        self.limits.max_math_depth,
                        "structured reference",
                    )
                    .map_err(Error::Limit)?;
                }
                ']' => {
                    level -= 1;
                    if level == 0 {
                        self.rest = &self.rest[i + 1..];
                        return Ok(());
                    }
                }
                _ => (),
            }
        }
        Err(Invalid)
    }

    fn array(&mut self, depth: usize) -> Parsed<(Expr<'a>, usize)> {
        let mut rows = Vec::new();
        let mut row = Vec::new();
        let mut height = 1;
        loop {
            let (expr, h) = self.expression(0, depth + 1, false)?;
            if !matches!(
                expr,
                Expr::Atom(_) | Expr::Text(_) | Expr::Name(_) | Expr::Unary("+" | "-", _)
            ) {
                return Err(Unsupported);
            }
            height = height.max(h + 1);
            row.push(expr);
            if self.consume(",") {
                continue;
            }
            if rows.first().is_some_and(|r: &Vec<_>| r.len() != row.len()) {
                return Err(Invalid);
            }
            rows.push(std::mem::take(&mut row));
            if self.consume("}") {
                break;
            }
            if !self.consume(";") {
                return Err(Invalid);
            }
        }
        Ok((
            Expr::Grid {
                rows,
                aligned: false,
            },
            height,
        ))
    }

    fn primary(&mut self, depth: usize, union: bool) -> Parsed<(Expr<'a>, usize)> {
        let raw = self.rest;
        let first = raw.chars().next().ok_or(Invalid)?;
        if first == '[' {
            self.brackets(depth)?;
            if self
                .rest
                .chars()
                .next()
                .is_some_and(|c| c.is_alphanumeric() || c == '_')
            {
                self.name()?;
                if !self.consume("!") {
                    return Err(Invalid);
                }
                self.name()?;
            }
            return Ok((Expr::Ref(&raw[..raw.len() - self.rest.len()]), 1));
        }
        if self.consume("{") {
            return self.array(depth);
        }
        if matches!(first, '+' | '-' | '@') {
            self.rest = &raw[1..];
            let (value, height) = self.expression(8, depth + 1, union)?;
            return Ok((Expr::Unary(&raw[..1], Box::new(value)), height + 1));
        }
        if self.consume("(") {
            let (value, height) = self.expression(0, depth + 1, true)?;
            if !self.consume(")") {
                return Err(Invalid);
            }
            return Ok((Expr::Group(Box::new(value)), height + 1));
        }
        if first == '"' {
            self.quoted('"')?;
            return Ok((Expr::Text(&raw[..raw.len() - self.rest.len()]), 1));
        }
        if first == '#' {
            for error in [
                "#REF!", "#NULL!", "#DIV/0!", "#N/A", "#NUM!", "#VALUE!", "#NAME?", "#SPILL!",
                "#CALC!",
            ] {
                if self.consume(error) {
                    return Ok((Expr::Text(error), 1));
                }
            }
            return Err(Unsupported);
        }
        if first.is_ascii_digit() || first == '.' {
            return Ok((self.number()?, 1));
        }
        if matches!(first, ')' | ',' | '*' | '/' | '^' | '=' | '%' | '&') {
            return Err(Invalid);
        }
        let name = if first == '\'' {
            self.quoted('\'')?;
            &raw[..raw.len() - self.rest.len()]
        } else {
            self.name()?
        };
        if self.rest.starts_with('[') {
            self.brackets(depth)?;
            return Ok((Expr::Ref(&raw[..raw.len() - self.rest.len()]), 1));
        }
        if self.consume("!") {
            self.name()?;
            return Ok((Expr::Ref(&raw[..raw.len() - self.rest.len()]), 1));
        }
        if first == '\'' {
            return Err(Invalid);
        }
        if self.consume("(") {
            let mut args = Vec::new();
            let mut height = 1;
            self.rest = self.rest.trim_start();
            if !self.consume(")") {
                loop {
                    self.rest = self.rest.trim_start();
                    let (arg, h) = if self.rest.starts_with([',', ')']) {
                        self.charge(depth + 1)?;
                        (Expr::Missing, 1)
                    } else {
                        self.expression(0, depth + 1, false)?
                    };
                    height = height.max(h + 1);
                    args.push(arg);
                    if self.consume(")") {
                        break;
                    }
                    if !self.consume(",") {
                        return Err(Invalid);
                    }
                }
            }
            if name.eq_ignore_ascii_case("SQRT")
                && args.len() == 1
                && !matches!(args[0], Expr::Missing)
            {
                return Ok((
                    Expr::Root {
                        body: Box::new(args.remove(0)),
                        degree: None,
                    },
                    height,
                ));
            }
            return Ok((Expr::Function(name, args), height));
        }
        if parse_cell_range(name).is_ok() {
            Ok((Expr::Ref(name), 1))
        } else if name.contains('$') {
            Err(Invalid)
        } else {
            Ok((Expr::Name(name), 1))
        }
    }

    // Right operands require a strictly higher binding power. Even ^ is
    // left associative in Excel. Bound both parser stack and resulting tree.
    fn expression(&mut self, min: u8, depth: usize, union: bool) -> Parsed<(Expr<'a>, usize)> {
        self.charge(depth)?;
        self.rest = self.rest.trim_start();
        let (mut left, mut height) = self.primary(depth, union)?;
        loop {
            let before = self.rest;
            self.rest = self.rest.trim_start();
            let intersect = before.len() != self.rest.len()
                && self.rest.chars().next().is_some_and(|c| {
                    c.is_alphabetic() || matches!(c, '$' | '\'' | '[' | '(' | '_')
                });
            let Some((op, bp)) = (if intersect {
                Some((" ", 10))
            } else if union && self.rest.starts_with(',') {
                Some((",", 9))
            } else {
                [
                    ("<>", 1),
                    ("<=", 1),
                    (">=", 1),
                    ("=", 1),
                    ("<", 1),
                    (">", 1),
                    ("&", 2),
                    ("+", 3),
                    ("-", 3),
                    ("*", 4),
                    ("/", 4),
                    ("^", 5),
                    ("%", 6),
                    ("#", 12),
                    (":", 11),
                ]
                .into_iter()
                .find(|(op, _)| self.rest.starts_with(op))
            }) else {
                break;
            };
            if bp < min {
                self.rest = before;
                break;
            }
            if !intersect {
                self.rest = &self.rest[op.len()..];
            }
            self.charge(depth)?;
            if matches!(op, "%" | "#") {
                height += 1;
                left = Expr::Unary(op, Box::new(left));
            } else {
                let (right, h) = self.expression(bp + 1, depth + 1, union)?;
                height = height.max(h) + 1;
                left = Expr::Binary(op, Box::new(left), Box::new(right));
            }
            check_limit(height + depth - 1, self.limits.max_math_depth, "math depth")
                .map_err(Error::Limit)?;
        }
        Ok((left, height))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::latex;
    fn convert(s: &str) -> String {
        let Ok(expr) = read(s, &ParseLimits::default()).unwrap() else {
            panic!("failed to parse {s}")
        };
        latex::write(&expr, 4096).unwrap()
    }
    #[test]
    fn operators_and_spelling() {
        assert_eq!(convert("-2^2"), "(-2)^{2}");
        assert_eq!(convert("2^3^2"), "(2^{3})^{2}");
        assert_eq!(convert("1.25E-3%"), r"1.25E-3\%");
        assert_eq!(convert("PI()"), r"\operatorname{PI}()");
        assert_eq!(convert("A1/B1"), r"\frac{\mathrm{A1}}{\mathrm{B1}}");
        assert_eq!(
            convert("=SUM(A1:A10)"),
            r"\operatorname{SUM}(\mathrm{A1:A10})"
        );
    }
    #[test]
    fn bounded_left_and_right_recursion() {
        for s in [
            "1+".repeat(200) + "1",
            "(".repeat(200) + "1" + &")".repeat(200),
        ] {
            assert!(read(&s, &ParseLimits::default()).is_err());
        }
    }
}
