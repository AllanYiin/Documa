//! The only evidence used for presentation rewrites is a selected literal cell.
//! Store the start of its contiguous numeric run so a range check never expands it.
use crate::ast::Expr;
use office_core::{LogicalUnit, parse_cell_range};
use std::collections::BTreeMap;

#[derive(Default)]
pub(crate) struct Evidence(BTreeMap<(u32, u32), (u32, bool)>);

fn address(s: &str) -> Option<(u32, u32)> {
    if s.contains(['$', ':', '!']) {
        return None;
    }
    parse_cell_range(s).ok().map(|(a, _)| a)
}

impl Evidence {
    pub fn collect(unit: &LogicalUnit, visible: impl Fn(u32, u32) -> bool) -> Self {
        let mut map = BTreeMap::new();
        for block in &unit.blocks {
            let Some(records) = block
                .metadata
                .get("cell_records")
                .and_then(|v| v.as_array())
            else {
                continue;
            };
            for r in records {
                if !r["formula"].is_null()
                    || !r["date_iso"].is_null()
                    || !matches!(
                        r["data_type"].as_str(),
                        Some("integer" | "float" | "number")
                    )
                {
                    continue;
                }
                let Some(number) = r["raw_value"].as_f64().filter(|n| n.is_finite()) else {
                    continue;
                };
                let Some((row, col)) = r["address"].as_str().and_then(address) else {
                    continue;
                };
                if !visible(row, col) {
                    continue;
                }
                let first = row
                    .checked_sub(1)
                    .and_then(|prev| map.get(&(prev, col)))
                    .map_or(row, |&(start, _)| start);
                map.insert((row, col), (first, number != 0.0));
            }
        }
        Self(map)
    }
    fn cell<'a>(&self, e: &Expr<'a>, nonzero: bool) -> Option<Expr<'a>> {
        let Expr::Ref(s) = e else { return None };
        let (_, nz) = self.0.get(&address(s)?)?;
        if nonzero && !nz {
            return None;
        }
        let i = s.find(|c: char| c.is_ascii_digit())?;
        Some(Expr::Script {
            base: Box::new(Expr::Atom(&s[..i])),
            sub: Some(Box::new(Expr::Atom(&s[i..]))),
            sup: None,
        })
    }
    fn square<'a>(&self, e: &Expr<'a>) -> Option<Expr<'a>> {
        let Expr::Binary("^", a, b) = e else {
            return None;
        };
        if !matches!(**b, Expr::Atom("2")) {
            return None;
        }
        Some(Expr::Binary(
            "^",
            Box::new(self.cell(a, false)?),
            Box::new(Expr::Atom("2")),
        ))
    }
    pub fn rewrite<'a>(&self, e: &Expr<'a>) -> Option<Expr<'a>> {
        use Expr::*;
        match e {
            Binary("/", a, b) => Some(Fraction(
                Box::new(self.cell(a, false)?),
                Box::new(self.cell(b, true)?),
            )),
            Root { degree: None, body } => {
                let Binary("+", x, y) = body.as_ref() else {
                    return None;
                };
                Some(Root {
                    degree: None,
                    body: Box::new(Binary(
                        "+",
                        Box::new(self.square(x)?),
                        Box::new(self.square(y)?),
                    )),
                })
            }
            Function(name, args) if name.eq_ignore_ascii_case("PI") && args.is_empty() => {
                Some(Atom("π"))
            }
            Function(name, args)
                if name.eq_ignore_ascii_case("SUM") || name.eq_ignore_ascii_case("AVERAGE") =>
            {
                let [Binary(":", first, last)] = args.as_slice() else {
                    return None;
                };
                let (Ref(a), Ref(b)) = (&**first, &**last) else {
                    return None;
                };
                let (lo, col) = address(a)?;
                let (hi, last_col) = address(b)?;
                if lo > hi || col != last_col || self.0.get(&(hi, col))?.0 > lo {
                    return None;
                }
                let idx = a.find(|c: char| c.is_ascii_digit())?;
                let symbol = &a[..idx];
                let sum = Nary {
                    symbol: "∑",
                    lower: Some(Box::new(Row(vec![Atom("i="), Atom(&a[idx..])]))),
                    upper: Some(Box::new(Atom(&b[idx..]))),
                    body: Box::new(Script {
                        base: Box::new(Atom(symbol)),
                        sub: Some(Box::new(Atom("i"))),
                        sup: None,
                    }),
                };
                if name.eq_ignore_ascii_case("SUM") {
                    Some(sum)
                } else {
                    Some(Fraction(Box::new(sum), Box::new(Integer(hi - lo + 1))))
                }
            }
            Function(name, args) if name.eq_ignore_ascii_case("IF") => {
                let [Binary(">", condition, zero), value @ Ref(b), Atom("0")] = args.as_slice()
                else {
                    return None;
                };
                let Ref(a) = condition.as_ref() else {
                    return None;
                };
                if !a.eq_ignore_ascii_case(b) || !matches!(**zero, Atom("0")) {
                    return None;
                }
                Some(Cases(vec![
                    (
                        self.cell(value, false)?,
                        Binary(
                            ">",
                            Box::new(self.cell(condition, false)?),
                            Box::new(Atom("0")),
                        ),
                    ),
                    (Atom("0"), Text("otherwise")),
                ]))
            }
            _ => None,
        }
    }
}
