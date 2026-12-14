use super::*;
use office_core::ParseLimits;
use office_math::{Equations, Occurrence};
use serde_json::Value;

pub(super) struct SlideMath<'a> {
    pub equations: &'a mut Equations,
    pub limits: &'a ParseLimits,
    pub hash: &'a str,
}

struct Host<'a> {
    block: &'a str,
    source: &'a str,
    part: &'a str,
    path: &'a [usize],
    cell: Option<(&'a str, u64, u64)>,
}

// Keep the same shape numbering as parse_slide, even for alternate branches.
fn shapes<'a>(
    node: &'a Node,
    path: &mut Vec<usize>,
    out: &mut Vec<(&'a Node, Vec<usize>, bool)>,
    selected: bool,
) {
    for child in &node.children {
        let active = selected
            && (node.name != "AlternateContent"
                || node
                    .child("Choice")
                    .or_else(|| node.child("Fallback"))
                    .is_some_and(|n| n.ordinal == child.ordinal));
        match child.name.as_str() {
            "sp" | "cxnSp" | "graphicFrame" | "pic" => {
                let mut shape_path = path.clone();
                shape_path.push(child.ordinal);
                out.push((child, shape_path, active));
            }
            "grpSp" => {
                path.push(child.ordinal);
                shapes(child, path, out, active);
                path.pop();
            }
            _ => shapes(child, path, out, active),
        }
    }
}

impl SlideMath<'_> {
    pub fn slide(
        &mut self,
        slide: &Node,
        part: &str,
        unit: &mut LogicalUnit,
        package: &OoxmlPackage,
        images: bool,
    ) -> Result<()> {
        if slide.descendants("oMath").is_empty() && slide.descendants("oleObj").is_empty() {
            return Ok(());
        }
        let mut nodes = Vec::new();
        shapes(slide, &mut vec![], &mut nodes, true);
        let tables: Vec<_> = nodes
            .iter()
            .filter(|(n, _, _)| !n.descendants("tbl").is_empty())
            .collect();
        for block in &mut unit.blocks {
            if block.kind != "table"
                && let Some(z) = block.metadata.get("z_order").and_then(Value::as_u64)
            {
                let Some((node, path, true)) = nodes.get(z as usize - 1) else {
                    continue;
                };
                if node.descendants("oMath").is_empty() {
                    if let Some(ole) = node
                        .descendants("oleObj")
                        .into_iter()
                        .find(|n| office_math::is_equation(n))
                    {
                        let mut anchor =
                            json!({"block_id":block.id,"shape_path":path,"start":0,"end":0});
                        if images
                            && let Some(rid) = node
                                .descendants("blip")
                                .first()
                                .and_then(|b| b.attr("embed"))
                        {
                            anchor["preview_rel"] = json!(rid);
                        }
                        let id = self.equations.add_ole(
                            self.hash,
                            Occurrence {
                                node: ole,
                                part,
                                locator: format!("sp[{}]/oleObj[{}]", node.ordinal, ole.ordinal),
                                source_ref: &block.source_refs[0],
                                anchor,
                                original: "",
                                display: true,
                            },
                            package,
                            self.limits,
                        )?;
                        block.metadata.insert("math_ids".into(), json!([id]));
                    }
                    continue;
                }
                let host = Host {
                    block: &block.id,
                    source: &block.source_refs[0],
                    part,
                    path,
                    cell: None,
                };
                let mut ids = Vec::new();
                let mut text = String::new();
                self.paragraphs(node, &host, &mut text, &mut ids)?;
                if !ids.is_empty() {
                    block.text = text;
                    block.metadata.insert("math_ids".into(), json!(ids));
                }
            } else if block.kind == "table" {
                let Some(index) = unit.tables.iter().position(|t| t.block_id == block.id) else {
                    continue;
                };
                let Some((node, path, true)) = tables.get(index).copied() else {
                    continue;
                };
                let table = &mut unit.tables[index];
                let Some(cells) = table
                    .metadata
                    .get_mut("cells")
                    .and_then(Value::as_array_mut)
                else {
                    continue;
                };
                let mut ids = Vec::new();
                let mut iter = cells.iter_mut();
                for cell in node.descendants("tc") {
                    if matches!(cell.attr("hMerge"), Some("1" | "true"))
                        || matches!(cell.attr("vMerge"), Some("1" | "true"))
                    {
                        continue;
                    }
                    let Some(record) = iter.next() else { break };
                    let mut cell_ids = Vec::new();
                    let host = Host {
                        block: &block.id,
                        source: record["source_ref"]
                            .as_str()
                            .unwrap_or(&block.source_refs[0]),
                        part,
                        path,
                        cell: Some((
                            &table.id,
                            record["row"].as_u64().unwrap_or(1),
                            record["column"].as_u64().unwrap_or(1),
                        )),
                    };
                    let mut text = String::new();
                    self.paragraphs(cell, &host, &mut text, &mut cell_ids)?;
                    if !cell_ids.is_empty() {
                        record["math_ids"] = json!(cell_ids);
                        record["text"] = json!(text);
                        ids.extend(cell_ids);
                    }
                }
                if !ids.is_empty() {
                    block.metadata.insert("math_ids".into(), json!(ids));
                    block.metadata.insert("cells".into(), json!(cells));
                }
            }
        }
        Ok(())
    }

    pub fn notes(&mut self, shapes: &[&Node], part: &str, block: &mut Block) -> Result<()> {
        let mut text = String::new();
        let mut ids = Vec::new();
        for shape in shapes {
            let host = Host {
                block: &block.id,
                source: &block.source_refs[0],
                part,
                path: &[shape.ordinal],
                cell: None,
            };
            self.paragraphs(shape, &host, &mut text, &mut ids)?;
        }
        if !ids.is_empty() {
            block.text = text;
            block.metadata.insert("math_ids".into(), json!(ids));
        }
        Ok(())
    }

    fn paragraphs(
        &mut self,
        node: &Node,
        host: &Host<'_>,
        text: &mut String,
        ids: &mut Vec<String>,
    ) -> Result<()> {
        for (idx, p) in node.descendants("p").into_iter().enumerate() {
            let mut line = String::new();
            let mut positions = Vec::new();
            collect(p, &mut line, &mut positions, false);
            if line.trim().is_empty() && positions.is_empty() {
                continue;
            }
            if !text.is_empty() {
                text.push('\n')
            }
            let mut offset = text.chars().count();
            let mut previous = 0;
            for (eq, display, begin, finish) in positions {
                let start = offset + line[previous..begin].chars().count();
                let original = &line[begin..finish];
                let end = start + original.chars().count();
                offset = end;
                previous = finish;
                let mut anchor = json!({"block_id":host.block,"shape_path":host.path,"paragraph_index":idx+1,"start":start,"end":end});
                if let Some((id, row, col)) = host.cell {
                    anchor["table_id"] = json!(id);
                    anchor["row"] = json!(row);
                    anchor["column"] = json!(col);
                }
                ids.push(self.equations.add_omml(
                    self.hash,
                    Occurrence {
                        node: eq,
                        part: host.part,
                        source_ref: host.source,
                        locator: format!(
                            "sp[{}]/p[{}]/oMath[{}]",
                            node.ordinal, p.ordinal, eq.ordinal
                        ),
                        original,
                        display,
                        anchor,
                    },
                    self.limits,
                    |_| false,
                )?);
            }
            text.push_str(&line);
        }
        Ok(())
    }
}

fn collect<'a>(
    n: &'a Node,
    text: &mut String,
    positions: &mut Vec<(&'a Node, bool, usize, usize)>,
    display: bool,
) {
    if n.name == "AlternateContent" {
        if let Some(branch) = n.child("Choice").or_else(|| n.child("Fallback")) {
            collect(branch, text, positions, display);
        }
    } else if n.is_math && n.name == "oMath" {
        let begin = text.len();
        for t in n.descendants("t") {
            text.push_str(&t.content());
        }
        positions.push((n, display, begin, text.len()));
    } else if n.name == "t" {
        text.push_str(&n.content());
    } else {
        let display = display || (n.is_math && n.name == "oMathPara");
        for c in &n.children {
            collect(c, text, positions, display);
        }
    }
}
