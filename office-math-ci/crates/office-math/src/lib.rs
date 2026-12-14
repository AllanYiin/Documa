//! Office equation readers and emitters. Document selection and source
//! locations belong to the calling format adapter.
#![forbid(unsafe_code)]

mod ast;
mod excel;
mod latex;
mod mathml;
mod mtef;
pub use mtef::is_equation;
mod omml;
mod simplify;

#[cfg(feature = "fuzzing")]
pub mod fuzzing {
    use super::*;
    fn emit(tree: &ast::Expr<'_>) {
        let _ = latex::write(tree, 65536);
        let _ = mathml::write(tree, false, 65536);
    }
    pub fn excel(data: &[u8]) {
        if let Ok(s) = std::str::from_utf8(data)
            && let Ok(Ok(tree)) = super::excel::read(s, &ParseLimits::default())
        {
            emit(&tree);
        }
    }
    pub fn omml(data: &[u8]) {
        let limits = ParseLimits::default();
        if let Ok(n) = office_ooxml::xml::parse_math_xml(data, &limits)
            && let Ok(Ok(tree)) = super::omml::read(&n, &limits, |_| false)
        {
            emit(&tree);
        }
    }
    pub fn mtef(data: &[u8]) {
        let mut format = "ole_unknown";
        if let Ok(tree) = super::mtef::decode(data, &ParseLimits::default(), &mut format) {
            emit(&tree);
        }
    }
}

use office_core::{ParseLimits, Result, Warning, check_limit, sha256_hex};
use office_ooxml::Node;
use serde_json::{Value, json};
use std::collections::BTreeMap;

/// A native equation occurrence. Keep the host location separate from its content.
pub struct Occurrence<'a> {
    pub node: &'a Node,
    pub part: &'a str,
    pub locator: String,
    pub source_ref: &'a str,
    pub anchor: Value,
    pub original: &'a str,
    pub display: bool,
}

#[derive(Default)]
pub struct Equations {
    both: bool,
    items: Vec<Value>,
    warnings: Vec<Warning>,
    count: usize,
    bytes: usize,
}

struct Source<'a> {
    normalized_style: bool,
    preview: Option<String>,
    format: &'a str,
    display: &'a str,
    part: &'a str,
    locator: String,
    source_ref: &'a str,
    anchor: Value,
    original: &'a str,
}

impl Equations {
    pub fn new(options: &office_core::ParseOptions) -> Self {
        Self {
            both: options.math_output == "both",
            ..Self::default()
        }
    }
    pub fn add_omml(
        &mut self,
        hash: &str,
        occurrence: Occurrence<'_>,
        limits: &ParseLimits,
        excluded: impl Fn(&Node) -> bool,
    ) -> Result<String> {
        let Occurrence {
            node,
            part,
            locator,
            source_ref,
            anchor,
            original,
            display,
        } = occurrence;
        let mut normalized_style = false;
        let tree = omml::read(node, limits, |n| {
            normalized_style |= omml::normalizes_style(n);
            excluded(n)
        })?;
        self.record(
            hash,
            Source {
                format: "omml",
                normalized_style,
                preview: None,
                display: if display { "display" } else { "inline" },
                part,
                locator,
                source_ref,
                anchor,
                original,
            },
            limits,
            tree,
            None,
        )
    }

    pub fn worksheet(
        &mut self,
        doc: &office_core::OfficeDocument,
        unit: &mut office_core::LogicalUnit,
        part: &str,
        options: &office_core::ParseOptions,
        visible: impl Fn(u32, u32) -> bool,
    ) -> Result<()> {
        if options.math_output == "off" || options.formula_mode == "cached_value" {
            return Ok(());
        }
        let format = if doc.format == office_core::OfficeFormat::Xls {
            "xls_formula"
        } else {
            "xlsx_formula"
        };
        let evidence = (options.math_mode == "mathematical")
            .then(|| simplify::Evidence::collect(unit, visible));
        for block in &mut unit.blocks {
            let Some(records) = block
                .metadata
                .get_mut("cell_records")
                .and_then(Value::as_array_mut)
            else {
                continue;
            };
            let mut ids = Vec::new();
            for record in records {
                let Some(original) = record["formula"].as_str() else {
                    continue;
                };
                if options.external_links == "ignore"
                    && original.contains('[')
                    && original.contains('!')
                {
                    continue;
                }
                let address = record["address"].as_str().expect("cell record address");
                let source = Source {
                    normalized_style: false,
                    preview: None,
                    format,
                    display: "cell",
                    part,
                    locator: format!("sheet[{}]/{address}", unit.number),
                    source_ref: record["source_ref"].as_str().expect("cell record source"),
                    anchor: json!({"block_id":block.id,"address":address,"row":record["row"],"column":record["column"]}),
                    original,
                };
                let tree = excel::read(original, &options.limits)?;
                let id = self.record(
                    &doc.source_hash,
                    source,
                    &options.limits,
                    tree,
                    evidence.as_ref(),
                )?;
                record["math_ids"] = json!([id]);
                ids.push(id);
            }
            if !ids.is_empty() {
                block.metadata.insert("math_ids".into(), json!(ids));
            }
        }
        Ok(())
    }

    /// Charge every serialized occurrence of a reference, including the copies
    /// in the table and its host block. IDs are generated ASCII, never input.
    fn charge_ids(&mut self, ids: Option<&Value>, siblings: usize) {
        if let Some(ids) = ids.and_then(Value::as_array) {
            let mut n = r#""math_ids":[]"#.len() + usize::from(siblings > 1);
            n += ids.len().saturating_sub(1);
            for id in ids {
                n += 2 + id.as_str().expect("generated math ID").len();
            }
            self.bytes = self.bytes.saturating_add(n);
        }
    }

    fn charge_cells(&mut self, cells: Option<&Value>) {
        for cell in cells.and_then(Value::as_array).into_iter().flatten() {
            if let Some(fields) = cell.as_object() {
                self.charge_ids(fields.get("math_ids"), fields.len());
            }
            for paragraph in cell
                .get("paragraphs")
                .and_then(Value::as_array)
                .into_iter()
                .flatten()
            {
                if let Some(fields) = paragraph["metadata"].as_object() {
                    self.charge_ids(fields.get("math_ids"), fields.len());
                }
            }
        }
    }

    /// Record bodies are charged during conversion. Finish the compact JSON
    /// byte budget before handing this unit to the enclosing document.
    pub fn finish_unit(
        &mut self,
        unit: &mut office_core::LogicalUnit,
        warnings: &mut Vec<Warning>,
        limits: &ParseLimits,
    ) -> Result<()> {
        if self.items.is_empty() {
            return Ok(());
        }
        // XLSX drawings are read before the cell records. Rotating the full
        // sequence preserves the sum of serialized order-field lengths.
        let drawings = self
            .items
            .partition_point(|item| item["anchor"].get("drawing_part").is_some());
        if drawings > 0 && drawings < self.items.len() {
            self.items.rotate_left(drawings);
            for (i, item) in self.items.iter_mut().enumerate() {
                item["order"] = json!(i + 1);
            }
        }
        let framing =
            r#""office_math":[]"#.len() + usize::from(!unit.metadata.is_empty()) + self.items.len()
                - 1;
        self.bytes = self.bytes.saturating_add(framing);
        for block in &unit.blocks {
            let meta = &block.metadata;
            self.charge_ids(meta.get("math_ids"), meta.len());
            self.charge_cells(meta.get("cells"));
            self.charge_cells(meta.get("cell_records"));
        }
        for table in &unit.tables {
            self.charge_cells(table.metadata.get("cells"));
        }
        for (i, warning) in self.warnings.iter().enumerate() {
            let n = serde_json::to_vec(warning)
                .expect("serializable math warning")
                .len()
                + usize::from(i > 0 || !warnings.is_empty());
            self.bytes = self.bytes.saturating_add(n);
        }
        check_limit(self.bytes, limits.max_math_bytes, "math bytes")?;
        unit.metadata.insert(
            "office_math".into(),
            Value::Array(std::mem::take(&mut self.items)),
        );
        warnings.append(&mut self.warnings);
        Ok(())
    }

    fn record(
        &mut self,
        hash: &str,
        source: Source<'_>,
        limits: &ParseLimits,
        tree: std::result::Result<ast::Expr<'_>, ast::Failure>,
        evidence: Option<&simplify::Evidence>,
    ) -> Result<String> {
        self.count += 1;
        check_limit(self.count, limits.max_math_items, "math items")?;
        let Source {
            normalized_style,
            preview,
            format,
            display,
            part,
            locator,
            source_ref,
            anchor,
            original,
        } = source;
        let mode = if evidence.is_some() {
            "mathematical"
        } else if display == "cell" {
            "faithful"
        } else {
            "native"
        };
        let key = json!([hash, format, part, locator]).to_string();
        let id = format!("math_{}", sha256_hex(key.as_bytes()));
        let (status, codes, latex, mathml) = match tree {
            Ok(tree) => {
                let rewrite = evidence.and_then(|v| v.rewrite(&tree));
                let fallback = evidence.is_some() && rewrite.is_none();
                let tree = rewrite.unwrap_or(tree);
                let remaining = limits.max_math_bytes.saturating_sub(self.bytes);
                let tex = latex::write(&tree, remaining)?;
                let xml = if self.both {
                    Some(mathml::write(
                        &tree,
                        display == "display",
                        remaining.saturating_sub(tex.len()),
                    )?)
                } else {
                    None
                };
                if fallback {
                    self.warnings.push(Warning {
                        code: "MATH_UNPROVEN".into(),
                        message: "Kept faithful representation. No verified rewrite applies."
                            .into(),
                        context: BTreeMap::from([
                            ("id".into(), json!(id)),
                            ("source_ref".into(), json!(source_ref)),
                        ]),
                    });
                    ("fallback", vec!["MATH_UNPROVEN"], Some(tex), xml)
                } else if normalized_style {
                    ("converted", vec!["STYLE_NORMALIZED"], Some(tex), xml)
                } else {
                    ("converted", vec![], Some(tex), xml)
                }
            }
            Err(reason) => {
                let (status, code, message) = match reason {
                    ast::Failure::Unsupported => (
                        "unsupported",
                        "MATH_UNSUPPORTED",
                        "This equation is not supported.",
                    ),
                    ast::Failure::Invalid => ("invalid", "MATH_INVALID", "Incomplete equation."),
                };
                let code = match (format, status) {
                    ("ole_unknown" | "mtef3" | "mtef5", "unsupported") => "MTEF_UNSUPPORTED",
                    ("ole_unknown" | "mtef3" | "mtef5", "invalid") => "MTEF_INVALID",
                    _ => code,
                };
                self.warnings.push(Warning {
                    code: code.into(),
                    message: message.into(),
                    context: BTreeMap::from([
                        ("id".into(), json!(id)),
                        ("source_ref".into(), json!(source_ref)),
                    ]),
                });
                (status, vec![code], None, None)
            }
        };
        let item = json!({
            "id":id, "order":self.items.len()+1, "source_format":format,
            "display":display,
            "source_part":part,"locator":locator,"source_ref":source_ref,"anchor":anchor,
            "original":(!original.is_empty()).then_some(original),"source_asset_id":preview,
            "requested_mode":mode,"effective_mode":latex.as_ref().map(|_|if status=="fallback"{"faithful"}else{mode}),
            "status":status,"codes":codes,"latex":latex,"mathml":mathml
        });
        self.bytes = self.bytes.saturating_add(item.to_string().len());
        check_limit(self.bytes, limits.max_math_bytes, "math bytes")?;
        self.items.push(item);
        Ok(id)
    }
}
