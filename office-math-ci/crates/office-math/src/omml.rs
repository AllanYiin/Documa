use crate::ast::{Expr, Failure};
use office_core::{ParseLimits, Result, check_limit};
use office_ooxml::Node;

type Parsed<'a> = std::result::Result<Expr<'a>, Failure>;

pub fn read<'a>(
    root: &'a Node,
    limits: &ParseLimits,
    mut excluded: impl FnMut(&Node) -> bool,
) -> Result<Parsed<'a>> {
    // Charge the entire structure, including unknown nodes, before interpreting it.
    let mut count = 0;
    let mut stack = vec![(root, 1)];
    while let Some((n, depth)) = stack.pop() {
        count += 1;
        check_limit(depth, limits.max_math_depth, "math depth")?;
        check_limit(
            count + stack.len() + n.children.len(),
            limits.max_math_nodes,
            "math nodes",
        )?;
        check_limit(n.text.len(), limits.max_math_bytes, "math bytes")?;
        if excluded(n) {
            return Ok(Err(Failure::Invalid));
        }
        stack.extend(n.children.iter().map(|child| (child, depth + 1)));
    }
    Ok(parse(root))
}

/// Explicit typographic properties that the presentation writers discard.
/// In contrast, m:nor is interpreted as text and w:vanish controls selection.
pub(super) fn normalizes_style(n: &Node) -> bool {
    n.name == "rPr"
        && (n.children.iter().any(|prop| {
            matches!(
                prop.name.as_str(),
                "sty"
                    | "scr"
                    | "b"
                    | "i"
                    | "u"
                    | "rFonts"
                    | "sz"
                    | "szCs"
                    | "color"
                    | "highlight"
                    | "solidFill"
                    | "latin"
                    | "ea"
                    | "cs"
            )
        }) || n
            .attrs
            .keys()
            .any(|name| matches!(name.as_str(), "b" | "i" | "u" | "sz")))
}

fn property<'a>(node: &'a Node, group: &str, key: &str) -> Option<&'a str> {
    node.child(group)
        .filter(|p| p.is_math)?
        .child(key)
        .filter(|n| n.is_math)?
        .attr("val")
}

fn operand<'a>(node: &'a Node, key: &str) -> std::result::Result<Box<Expr<'a>>, Failure> {
    let mut found = node.children.iter().filter(|c| c.name == key);
    let child = found.next().ok_or(Failure::Invalid)?;
    if found.next().is_some() {
        return Err(Failure::Invalid);
    }
    Ok(Box::new(parse(child)?))
}

fn check_children(node: &Node, allowed: &[&str]) -> std::result::Result<(), Failure> {
    if node
        .children
        .iter()
        .any(|n| !n.is_math || !allowed.contains(&n.name.as_str()))
    {
        Err(Failure::Unsupported)
    } else {
        Ok(())
    }
}

fn parse(node: &Node) -> Parsed<'_> {
    use Failure::*;
    if !node.is_math {
        return Err(Unsupported);
    }
    let name = node.name.as_str();
    if name == "t" {
        return if !node.text.is_empty() && node.children.is_empty() {
            Ok(Expr::Atom(&node.text))
        } else {
            Err(Invalid)
        };
    }
    if !node.text.trim().is_empty() {
        return Err(Invalid);
    }
    match name {
        "oMath" | "num" | "den" | "r" | "e" | "deg" | "sub" | "sup" | "fName" | "lim" => {
            let mut parts = Vec::new();
            let text_run = name == "r"
                && node.children.iter().any(|n| {
                    n.is_math
                        && n.name == "rPr"
                        && n.child("nor")
                            .is_some_and(|v| !matches!(v.attr("val"), Some("0" | "false" | "off")))
                });
            for c in &node.children {
                if name == "r" && c.name == "rPr" {
                    continue;
                }
                if name == "r" && c.name != "t" {
                    return Err(Unsupported);
                }
                let part = parse(c)?;
                parts.push(match part {
                    Expr::Atom(s) if text_run => Expr::Text(s),
                    other => other,
                });
            }
            if parts.is_empty() {
                return Err(Invalid);
            }
            Ok(Expr::Row(parts))
        }
        "f" => {
            check_children(node, &["fPr", "num", "den"])?;
            let mut operands = node.children.iter().filter(|c| c.name != "fPr");
            if node
                .child("fPr")
                .and_then(|p| p.child("type"))
                .and_then(|t| t.attr("val"))
                .is_some_and(|v| v != "bar")
            {
                return Err(Unsupported);
            }
            let n = operands.next().ok_or(Invalid)?;
            let d = operands.next().ok_or(Invalid)?;
            if n.name != "num" || d.name != "den" || operands.next().is_some() {
                return Err(Invalid);
            }
            Ok(Expr::Fraction(Box::new(parse(n)?), Box::new(parse(d)?)))
        }
        "rad" => {
            check_children(node, &["radPr", "deg", "e"])?;
            let hidden = matches!(
                property(node, "radPr", "degHide"),
                Some("1" | "true" | "on")
            );
            let degree = if hidden || node.child("deg").is_none_or(|n| n.children.is_empty()) {
                None
            } else {
                Some(operand(node, "deg")?)
            };
            Ok(Expr::Root {
                degree,
                body: operand(node, "e")?,
            })
        }
        "sSub" | "sSup" | "sSubSup" => {
            let (sub, sup) = match name {
                "sSub" => {
                    check_children(node, &["sSubPr", "e", "sub"])?;
                    (Some(operand(node, "sub")?), None)
                }
                "sSup" => {
                    check_children(node, &["sSupPr", "e", "sup"])?;
                    (None, Some(operand(node, "sup")?))
                }
                _ => {
                    check_children(node, &["sSubSupPr", "e", "sub", "sup"])?;
                    (Some(operand(node, "sub")?), Some(operand(node, "sup")?))
                }
            };
            Ok(Expr::Script {
                base: operand(node, "e")?,
                sub,
                sup,
            })
        }
        "d" => {
            check_children(node, &["dPr", "e"])?;
            let open = property(node, "dPr", "begChr").unwrap_or("(");
            let close = property(node, "dPr", "endChr").unwrap_or(")");
            let sep = property(node, "dPr", "sepChr").unwrap_or("|");
            if ![open, close]
                .iter()
                .all(|s| matches!(*s, "(" | ")" | "[" | "]" | "{" | "}" | "|" | ""))
                || !matches!(sep, "," | ";" | "|" | "")
            {
                return Err(Unsupported);
            }
            let body = node
                .children
                .iter()
                .filter(|n| n.name == "e")
                .map(parse)
                .collect::<std::result::Result<Vec<_>, _>>()?;
            if body.is_empty() {
                return Err(Invalid);
            }
            Ok(Expr::Fence {
                open,
                body,
                sep,
                close,
            })
        }
        "func" => {
            check_children(node, &["funcPr", "fName", "e"])?;
            Ok(Expr::Call(operand(node, "fName")?, operand(node, "e")?))
        }
        "m" | "eqArr" => {
            let aligned = name == "eqArr";
            let mut rows = Vec::new();
            if aligned {
                check_children(node, &["eqArrPr", "e"])?;
                for entry in node.children.iter().filter(|e| e.name == "e") {
                    rows.push(vec![parse(entry)?]);
                }
            } else {
                check_children(node, &["mPr", "mr"])?;
                for row in node.children.iter().filter(|r| r.name == "mr") {
                    check_children(row, &["e"])?;
                    let mut cells = Vec::new();
                    for e in &row.children {
                        cells.push(if e.children.is_empty() && e.text.trim().is_empty() {
                            Expr::Missing
                        } else {
                            parse(e)?
                        });
                    }
                    if cells.is_empty() || rows.first().is_some_and(|r| r.len() != cells.len()) {
                        return Err(Invalid);
                    }
                    rows.push(cells);
                }
            }
            if rows.is_empty() {
                return Err(Invalid);
            }
            Ok(Expr::Grid { rows, aligned })
        }
        "limLow" | "limUpp" => {
            let upper = name == "limUpp";
            check_children(
                node,
                &[if upper { "limUppPr" } else { "limLowPr" }, "e", "lim"],
            )?;
            Ok(Expr::Limit {
                upper,
                base: operand(node, "e")?,
                bound: operand(node, "lim")?,
            })
        }
        "acc" | "bar" => {
            let mark = if name == "bar" {
                check_children(node, &["barPr", "e"])?;
                if property(node, "barPr", "pos") == Some("bot") {
                    "_"
                } else {
                    "¯"
                }
            } else {
                check_children(node, &["accPr", "e"])?;
                match property(node, "accPr", "chr").unwrap_or("̂") {
                    "^" | "̂" => "^",
                    "̇" | "˙" => "˙",
                    "̈" | "¨" => "¨",
                    "⃗" | "→" => "→",
                    "̃" | "~" => "~",
                    "̅" | "¯" => "¯",
                    _ => return Err(Unsupported),
                }
            };
            Ok(Expr::Accent {
                mark,
                body: operand(node, "e")?,
            })
        }
        "nary" => {
            check_children(node, &["naryPr", "sub", "sup", "e"])?;
            let symbol = property(node, "naryPr", "chr").unwrap_or("∫");
            if !matches!(symbol, "∑" | "∏" | "∫" | "∬" | "∭" | "∮") {
                return Err(Unsupported);
            }
            let bound = |key, flag| {
                if matches!(property(node, "naryPr", flag), Some("1" | "true" | "on"))
                    || node.child(key).is_none_or(|n| n.children.is_empty())
                {
                    Ok(None)
                } else {
                    operand(node, key).map(Some)
                }
            };
            Ok(Expr::Nary {
                symbol,
                lower: bound("sub", "subHide")?,
                upper: bound("sup", "supHide")?,
                body: operand(node, "e")?,
            })
        }
        _ => Err(Unsupported),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::latex;
    use office_ooxml::xml::parse_math_xml as parse_xml;

    #[test]
    fn strict_namespace_and_rebound_prefix() {
        let limits = ParseLimits::default();
        let xml = br#"<q:oMath xmlns:q="http://purl.oclc.org/ooxml/officeDocument/math">
            <q:r><q:t>1</q:t></q:r><q:r xmlns:q="urn:other"><q:t>2</q:t></q:r>
        </q:oMath>"#;
        let mut node = parse_xml(xml, &limits).unwrap();
        assert!(node.is_math);
        assert!(!node.children[1].is_math);
        assert!(matches!(
            read(&node, &limits, |_| false).unwrap(),
            Err(Failure::Unsupported)
        ));
        node.children.pop();
        let Ok(tree) = read(&node, &limits, |_| false).unwrap() else {
            panic!("expected a number")
        };
        assert_eq!(latex::write(&tree, 1).unwrap(), "1");
    }

    #[test]
    fn does_not_reinterpret_a_partial_fraction_or_tex_commands() {
        let limits = ParseLimits::default();
        let xml = br#"<oMath xmlns="http://schemas.openxmlformats.org/officeDocument/2006/math">
            <f><num><r><t>x</t></r></num></f></oMath>"#;
        let node = parse_xml(xml, &limits).unwrap();
        assert!(matches!(
            read(&node, &limits, |_| false).unwrap(),
            Err(Failure::Invalid)
        ));
        let literal = Expr::Atom(r"\alpha{a_b}&%");
        assert_eq!(
            latex::write(&literal, 100).unwrap(),
            r"\backslash{}alpha\{a\_b\}\&\%"
        );
        assert!(latex::write(&literal, 12).is_err());
    }
}
