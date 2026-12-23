//! Document-specific reconstruction example, run inside Documa native/pdf.
#![forbid(unsafe_code)]
use pdf_core::{PdfDocument, PositionedGlyph};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{fs, path::Path};
mod math;
mod tables;

type Run<'a> = Vec<&'a PositionedGlyph>;
type Rule = [f64; 3];
const SHA: &str = "ae4636a018e99d7c16296d8e11477b3f75e414d6172150aec36b20dc4b8d01aa";
fn x(g: &PositionedGlyph) -> f64 {
    g.origin[0]
}
fn y(g: &PositionedGlyph) -> f64 {
    792. - g.origin[1]
}
fn end(g: &PositionedGlyph) -> f64 {
    x(g) + g.advance[0]
}
fn mid(g: &PositionedGlyph) -> f64 {
    f64::midpoint(x(g), end(g))
}
fn font(g: &PositionedGlyph) -> &str {
    g.font_resource.as_deref().unwrap_or("")
}
fn raw(gs: &Run) -> String {
    gs.iter().map(|g| g.unicode.as_str()).collect()
}
fn bounds(gs: &Run) -> RuleBox {
    let mut b = [612., 792., 0., 0.];
    for g in gs {
        b[0] = x(g).min(b[0]);
        b[1] = (y(g) - 0.8 * g.font_size).min(b[1]);
        b[2] = end(g).max(b[2]);
        b[3] = (y(g) + 0.2 * g.font_size).max(b[3]);
    }
    b.map(|a| (a * 100.).round() / 100.)
}
type RuleBox = [f64; 4];
fn provenance(gs: &Run) -> Value {
    let mut ranges: Vec<[u64; 2]> = vec![];
    for g in gs {
        if let Some(r) = ranges.last_mut()
            && r[1] + 1 == g.source_ordinal
        {
            r[1] += 1;
        } else {
            ranges.push([g.source_ordinal; 2]);
        }
    }
    json!({"bbox_estimate":bounds(gs),"ordinals":ranges,"raw":raw(gs)})
}
fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<_> = std::env::args_os().collect();
    if args.len() != 3 {
        return Err("usage: cage <CAGE.pdf> <output-directory>".into());
    }
    let p = Path::new(&args[1]);
    if fs::metadata(p)?.len() != 1_346_329 {
        return Err("unexpected PDF length for this profile".into());
    }
    let b = fs::read(p)?;
    if format!("{:x}", Sha256::digest(&b)) != SHA {
        return Err("CAGE version mismatch".into());
    }
    let doc = PdfDocument::parse(&b)?;
    let (gs, rules) = doc.extract_positioned_rules()?;
    let pages: Vec<Run> = (0..17)
        .map(|i| gs.iter().filter(|g| g.page_index == i).collect())
        .collect();
    let text = doc.extract_text_v2(pdf_core::TextExtractionOptionsV2::default())?;
    let tables = tables::extract(&pages, &rules, &text.text);
    let eq = math::extract(&pages, &rules);
    let output = Path::new(&args[2]);
    fs::create_dir_all(output)?;
    for (name, v) in [("tables", &tables), ("equations", &eq)] {
        let j = json!({"sha256":SHA,"coordinates":"pt from top left, 1-based page, row, column and inclusive glyph ordinals",name:v});
        fs::write(
            output.join(format!("{name}.json")),
            serde_json::to_vec_pretty(&j)?,
        )?;
    }
    fs::write(output.join("equations.tex"), math::document(&eq))?;
    Ok(())
}
