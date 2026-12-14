//! Serialize plain text and math separately. Positions use Unicode scalar offsets.
use super::md;
use office_core::{LogicalUnit, Table};
use serde_json::Value;
use std::{
    collections::BTreeMap,
    io::{self, Write},
};

type Index<'a> = BTreeMap<&'a str, &'a Value>;
fn text(s: &str) -> String {
    md(s).replace('$', r"\$")
}

fn formula(item: &Value) -> Option<String> {
    let latex = item["latex"].as_str()?;
    Some(
        if item["display"] == "display" || latex.contains(['\n', '\r']) {
            format!("\n\n$$\n{latex}\n$$\n\n")
        } else {
            format!("${}$", latex)
        },
    )
}

fn annotated<'a>(
    plain: &str,
    items: &[&'a Value],
    in_table: bool,
    after: &mut Vec<&'a Value>,
) -> String {
    if items.is_empty() {
        return text(plain);
    }
    let mut chars = plain.chars();
    let mut pos = 0;
    let mut out = String::new();
    for &item in items {
        let a = &item["anchor"];
        let (Some(start), Some(end), Some(tex)) =
            (a["start"].as_u64(), a["end"].as_u64(), formula(item))
        else {
            after.push(item);
            continue;
        };
        if start < pos || end < start {
            after.push(item);
            continue;
        }
        out.push_str(&text(
            &chars
                .by_ref()
                .take((start - pos) as usize)
                .collect::<String>(),
        ));
        for _ in chars.by_ref().take((end - start) as usize) {}
        pos = end;
        if in_table && tex.contains(['|', '\n', '\r']) {
            out.push_str(&format!("[{}]", item["order"]));
            after.push(item);
        } else {
            out.push_str(&tex);
        }
    }
    out.push_str(&text(chars.as_str()));
    out
}

fn lookup<'a>(ids: &Value, index: &Index<'a>) -> Vec<&'a Value> {
    ids.as_array()
        .into_iter()
        .flatten()
        .filter_map(|id| index.get(id.as_str()?).copied())
        .collect()
}

fn table<'a>(
    t: &Table,
    index: &Index<'a>,
    after: &mut Vec<&'a Value>,
    out: &mut impl Write,
) -> io::Result<()> {
    let mut replacements = BTreeMap::new();
    if let Some(cells) = t.metadata.get("cells").and_then(Value::as_array) {
        for cell in cells {
            if cell.get("math_ids").is_none() {
                continue;
            }
            let (Some(r), Some(c)) = (cell["row"].as_u64(), cell["column"].as_u64()) else {
                continue;
            };
            let render = |p: &Value, items: Vec<&'a Value>, after: &mut Vec<&'a Value>| {
                annotated(p["text"].as_str().unwrap_or(""), &items, true, after)
            };
            let value = if let Some(parts) = cell["paragraphs"].as_array() {
                parts
                    .iter()
                    .map(|p| render(p, lookup(&p["metadata"]["math_ids"], index), after))
                    .collect::<Vec<_>>()
                    .join("<br>")
            } else {
                render(cell, lookup(&cell["math_ids"], index), after)
            };
            replacements.insert((r as usize, c as usize), value);
        }
    }
    let width = t.rows.iter().map(Vec::len).max().unwrap_or(0);
    for (r, row) in t.rows.iter().enumerate() {
        let rendered = (0..width)
            .map(|c| {
                replacements
                    .remove(&(r + 1, c + 1))
                    .unwrap_or_else(|| text(row.get(c).and_then(|v| v.as_deref()).unwrap_or("")))
            })
            .collect::<Vec<_>>();
        writeln!(out, "| {} |", rendered.join(" | "))?;
        if r == 0 {
            writeln!(out, "| {} |", vec!["---"; width].join(" | "))?;
        }
    }
    Ok(())
}

pub(super) fn write_unit(unit: &LogicalUnit, out: &mut impl Write) -> io::Result<()> {
    let index: Index<'_> = unit.metadata["office_math"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|item| Some((item["id"].as_str()?, item)))
        .collect();
    writeln!(out, "# {}\n", text(&unit.label))?;
    for b in &unit.blocks {
        let items = lookup(b.metadata.get("math_ids").unwrap_or(&Value::Null), &index);
        let mut after = Vec::new();
        if let Some(t) = unit.tables.iter().find(|t| t.block_id == b.id) {
            if b.metadata.contains_key("cell_records") {
                after.extend(items);
            }
            if t.rows.is_empty() {
                writeln!(out, "{}", text(&b.text))?;
            } else {
                table(t, &index, &mut after, out)?;
            }
        } else {
            let value = annotated(&b.text, &items, false, &mut after);
            if b.kind == "heading" && !value.starts_with('\n') {
                write!(out, "## ")?;
            }
            writeln!(out, "{}", value.trim_matches('\n'))?;
        }
        for item in after {
            let a = &item["anchor"];
            let mut label = text(item["source_ref"].as_str().unwrap_or_default());
            if a["table_id"].is_string() {
                label.push_str(&format!(" [R{}C{}]", a["row"], a["column"]));
            }
            let code = item["codes"]
                .as_array()
                .and_then(|v| v.first())
                .and_then(Value::as_str);
            match formula(item) {
                Some(tex) => {
                    writeln!(out, "\n- [{}] {label} {tex}", item["order"])?;
                    if let Some(code) = code {
                        writeln!(out, "  ({code})")?;
                    }
                }
                None => {
                    let original = if item["display"] == "cell" {
                        text(item["original"].as_str().unwrap_or(""))
                    } else {
                        String::new()
                    };
                    writeln!(
                        out,
                        "\n- {label} {original} ({})",
                        code.unwrap_or("MATH_UNSUPPORTED")
                    )?;
                }
            }
        }
        writeln!(out)?;
    }
    for item in unit.metadata["office_math"]
        .as_array()
        .into_iter()
        .flatten()
    {
        if item["anchor"]["drawing_part"].is_string() {
            let label = text(item["source_ref"].as_str().unwrap_or_default());
            let body = formula(item).unwrap_or_else(|| {
                format!(
                    "{} ({})",
                    text(item["original"].as_str().unwrap_or("")),
                    item["codes"][0].as_str().unwrap_or("MATH_UNSUPPORTED")
                )
            });
            writeln!(out, "{label} {body}")?;
        }
    }
    Ok(())
}
