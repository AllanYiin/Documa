use super::{PositionedGlyph as G, Rule, Run, Value, font, json, mid, provenance, raw, x, y};
use std::fmt::Write as _;
fn mathematical(g: &G) -> bool {
    matches!(
        font(g),
        "F25"
            | "F30"
            | "F31"
            | "F32"
            | "F33"
            | "F34"
            | "F35"
            | "F36"
            | "F37"
            | "F38"
            | "F72"
            | "F95"
            | "F96"
            | "F106"
    )
}
fn symbol(g: &G) -> String {
    let s = g.unicode.as_str();
    if s.chars().all(|c| c.is_ascii_alphabetic()) {
        match font(g) {
            "F37" | "F38" => return format!("\\mathcal{{{s}}}"),
            "F90" => return format!("\\mathtt{{{s}}}"),
            "F72" => return format!("\\mathbb{{{s}}}"),
            "F95" | "F96" => return format!("\\mathbf{{{s}}}"),
            _ => (),
        }
    }
    match s {
        "α" => "\\alpha ",
        "β" => "\\beta ",
        "θ" => "\\theta ",
        "π" => "\\pi ",
        "ρ" if font(g) == "F106" => "\\boldsymbol{\\rho}",
        "ρ" => "\\rho ",
        "Ω" => "\\Omega ",
        "ℓ" => "\\ell ",
        "−" => "-",
        "∩" => "\\cap ",
        "∈" => "\\in ",
        "∪" => "\\cup ",
        "∅" => "\\emptyset ",
        "∗" => "\\ast ",
        "′" => "\\prime ",
        "←" => "\\leftarrow ",
        "→" => "\\to ",
        "⋃" => "\\bigcup ",
        "⊕" => "\\oplus ",
        "⊆" => "\\subseteq ",
        "∀" => "\\forall ",
        "∃" => "\\exists ",
        "∧" => "\\wedge ",
        "≡" => "\\equiv ",
        "∼" => "\\sim ",
        "¬" => "\\neg ",
        "·" => "\\cdot ",
        "×" => "\\times ",
        "≤" => "\\le ",
        "{" => "\\{",
        "}" => "\\}",
        "∑" => "\\sum ",
        "∆" => "\\Delta ",
        "†" => "\\dagger ",
        "-" => "\\text{-}",
        "ˆ" | "¯" | "\u{338}" => panic!("unattached accent {s}"),
        _ => s,
    }
    .to_owned()
}
fn baseline(run: &[&G]) -> (f64, f64) {
    let max = run.iter().map(|a| a.font_size).fold(0., f64::max);
    let g = run
        .iter()
        .find(|g| {
            g.font_size >= max - 0.1 && font(g) != "F25" && !matches!(g.unicode.as_str(), "ˆ" | "¯")
        })
        .unwrap_or(&run[0]);
    (max, y(g))
}
fn covers(rule: &Rule, g: &G) -> bool {
    mid(g) > rule[0] - 0.05 && mid(g) < rule[2] + 0.05
}
fn level(g: &G, size: f64, base: f64) -> i32 {
    if g.font_size >= size * 0.85 {
        0
    } else if y(g) < base {
        -1
    } else {
        1
    }
}
fn append_delimiter(tex: &mut String, g: &G, base: f64) {
    let token = g.unicode.as_str();
    if font(g) == "F25" && matches!(token, "(" | ")" | "{" | "}" | "[" | "]") {
        let big = (y(g) - base).abs() > 12.;
        tex.push_str(match (big, matches!(token, "(" | "[" | "{")) {
            (true, true) => "\\Biggl",
            (true, false) => "\\Biggr",
            (false, true) => "\\bigl",
            _ => "\\bigr",
        });
    }
}
// Resolve the two sides of a stroke before processing script sizes.
// Side limits in fractions follow the operator, display limits straddle it.
fn render(run: &[&G], bars: &[Rule], depth: usize) -> String {
    assert!(depth < 10 && !run.is_empty());
    let (size, base) = baseline(run);
    let mut pos = 0;
    let mut tex = String::new();
    while pos < run.len() {
        let g = run[pos];
        let rest = &run[pos..];
        let token = g.unicode.as_str();
        if let Some(line) = bars.iter().find(|b| covers(b, g)) {
            let length = rest.iter().take_while(|t| covers(line, t)).count();
            let (above, below): (Run, Run) =
                rest[..length].iter().copied().partition(|t| y(t) < line[1]);
            if !above.is_empty() && !below.is_empty() {
                write!(
                    tex,
                    "\\frac{{{}}}{{{}}}",
                    render(&above, &[], depth + 1),
                    render(&below, &[], depth + 1)
                )
                .unwrap();
                pos += length;
                continue;
            }
            if above.is_empty() && y(g) - line[1] < 10. {
                write!(tex, "\\overline{{{}}}", symbol(g)).unwrap();
                pos += 1;
                continue;
            }
        }
        let script = level(g, size, base);
        if script != 0 {
            let length = rest
                .iter()
                .take_while(|t| level(t, size, base) == script || t.font_size < g.font_size * 0.85)
                .count();
            let sum = rest.get(length).is_some_and(|g| g.unicode == "∑") && script < 0;
            if sum {
                tex.push_str("\\sum\\limits");
            }
            let part = render(&rest[..length], &[], depth + 1);
            write!(
                tex,
                "{}{{{}}}",
                if script < 0 { '^' } else { '_' },
                part.trim()
            )
            .unwrap();
            pos += length + usize::from(sum);
            continue;
        }
        let next = rest.get(1).map_or("", |g| g.unicode.as_str());
        if (token == "ˆ" || token == "¯") && rest.len() > 1 {
            write!(
                tex,
                "\\{}{{{}}}",
                if token == "ˆ" { "hat" } else { "bar" },
                symbol(rest[1])
            )
            .unwrap();
            pos += 2;
            continue;
        }
        if token == "\u{338}" && next == "=" {
            tex.push_str("\\ne ");
            pos += 2;
            continue;
        }
        if token == "|" && next == "=" && x(rest[1]) - x(g) < 0.25 * size {
            tex.push_str("\\models ");
            pos += 2;
            continue;
        }
        append_delimiter(&mut tex, g, base);
        if matches!(font(g), "F30" | "F31" | "F32" | "F95")
            && token.chars().all(|c| c.is_ascii_alphabetic())
        {
            let length = rest
                .iter()
                .take_while(|v| {
                    font(v) == font(g) && v.unicode.chars().all(|c| c.is_ascii_alphanumeric())
                })
                .count();
            let name = raw(&rest[..length].to_vec());
            match name.as_str() {
                "argmax" => tex.push_str("\\arg\\max\\limits"),
                "log" => tex.push_str("\\log "),
                _ => write!(
                    tex,
                    "\\{}{{{name}}}",
                    if font(g) == "F95" { "mathbf" } else { "mathrm" }
                )
                .unwrap(),
            }
            pos += length;
            continue;
        }
        tex.push_str(&symbol(g));
        pos += 1;
    }
    tex
}
fn expression(gs: &Run, bars: &[Rule]) -> (String, Vec<Rule>) {
    let rules: Vec<_> = bars
        .iter()
        .copied()
        .filter(|b| {
            b[2] - b[0] < 160.
                && gs
                    .iter()
                    .any(|g| covers(b, g) && (0.0..10.0).contains(&(y(g) - b[1])))
        })
        .collect();
    let mut lines: Vec<Run> = vec![vec![]];
    let mut last = None;
    for &g in gs {
        if g.font_size > 9.5
            && font(g) != "F25"
            && !rules.iter().any(|b| {
                covers(b, g)
                    && (b[1] - y(g)).abs() < 11.
                    && gs
                        .iter()
                        .any(|t| covers(b, t) && y(t) < b[1] && (y(t) - b[1]).abs() < 10.)
            })
        {
            if let Some((px, py)) = last
                && y(g) - py > 10.
                && x(g) < px
            {
                lines.push(vec![]);
            }
            last = Some((x(g), y(g)));
        }
        lines.last_mut().unwrap().push(g);
    }
    let mut parts = vec![];
    for line in lines {
        let (_, b) = baseline(&line);
        let sub: Vec<_> = rules
            .iter()
            .copied()
            .filter(|r| (r[1] - b).abs() < 11.)
            .collect();
        parts.push(render(&line, &sub, 0).trim().to_owned());
    }
    let tex = if parts.len() == 2 && parts[0].ends_with('=') {
        parts.concat()
    } else if parts.len() == 1 {
        parts.remove(0)
    } else {
        let p: Vec<_> = parts
            .into_iter()
            .map(|s| {
                if s.contains('=') {
                    s.replacen('=', "&=", 1)
                } else {
                    format!("&{s}")
                }
            })
            .collect();
        format!(
            "\\begin{{aligned}}\n{}\n\\end{{aligned}}",
            p.join(" \\\\\n")
        )
    };
    (tex, rules)
}
pub fn extract(pages: &[Run], rules: &[Vec<Rule>]) -> Vec<Value> {
    let mut out = vec![];
    let mut expected = 1;
    for (i, page) in pages.iter().enumerate() {
        let p = i + 1;
        if !matches!(p,2..=6|10..=12) {
            continue;
        }
        let mut j = 0;
        while j < page.len() {
            let g = page[j];
            if !mathematical(g)
                || y(g)
                    < match p {
                        3 => 315.,
                        5 => 380.,
                        11 => 420.,
                        12 => 390.,
                        _ => 0.,
                    }
            {
                j += 1;
                continue;
            }
            let start = j;
            while j < page.len()
                && (mathematical(page[j])
                    || page[j].unicode == "-" && page.get(j + 1).is_some_and(|g| mathematical(g)))
            {
                j += 1;
            }
            if page[j - 1].unicode == "=" && page.get(j).is_some_and(|t| font(t) == "F90") {
                j += 1;
            }
            let gs = page[start..j].to_vec();
            let tag = format!("({expected})");
            let numbered = page.get(j..j + tag.len()).is_some_and(|v| {
                raw(&v.to_vec()) == tag
                    && ((275.0..282.0).contains(&x(v[0])) || (540.0..548.0).contains(&x(v[0])))
            });
            let id = if numbered {
                expected += 1;
                Some(expected - 1)
            } else {
                None
            };
            if !numbered && (gs.len() < 2 || gs.iter().all(|g| g.font_size < 8.)) {
                continue;
            }
            let (tex, bars) = expression(&gs, &rules[i]);
            out.push(
                json!({"number":id,"page":p,"latex":tex,"strokes":bars,"source":provenance(&gs)}),
            );
        }
    }
    assert_eq!(expected, 34, "missing equation {expected}");
    out
}
pub fn document(eq: &[Value]) -> String {
    let mut s = String::from(
        "\\documentclass[12pt]{article}\n\\usepackage{amsmath,amssymb}\n\\setlength{\\textwidth}{460pt}\\setlength{\\oddsidemargin}{4pt}\\setlength{\\textheight}{640pt}\\setlength{\\topmargin}{-25pt}\n\\begin{document}\n",
    );
    for e in eq.iter().filter(|e| e["number"].is_number()) {
        let n = e["number"].as_u64().unwrap();
        if matches!(n, 1 | 10 | 19 | 28 | 31) {
            if n > 1 && n != 31 {
                s.push_str("\\clearpage\n");
            }
            let span = match n {
                1 => "01--09",
                10 => "10--18",
                19 => "19--27",
                28 => "28--30",
                _ => "31--33",
            };
            let title = match n {
                1 => "Attribution graphs",
                10 => "Map construction",
                19 => "Generation and training",
                28 => "Evidence-boundary overrun",
                _ => "Evaluation metrics",
            };
            writeln!(s,"\\noindent\\normalsize\\textsf{{CAGE \\hfill EQUATIONS / {span}}}\\par\\medskip\\hrule\\section*{{{title}}}\\normalsize").unwrap();
        }
        writeln!(s,"% Source page {}\n\\par\\medskip\\noindent{{\\scriptsize\\sffamily p. {}}}\\nopagebreak\\vspace{{-1.4em}}\\begin{{equation}}\\tag{{{n}}}\n{}\n\\end{{equation}}",e["page"],e["page"],e["latex"].as_str().unwrap()).unwrap();
    }
    for (index, e) in eq.iter().filter(|e| e["number"].is_null()).enumerate() {
        if index % 16 == 0 {
            s.push_str("\\clearpage\n\\noindent\\normalsize\\textsf{CAGE \\hfill IN-TEXT EXPRESSIONS}\\par\\medskip\\hrule\\section*{Inline notation}\n");
        }
        let count = index + 1;
        writeln!(s,"\\noindent\\makebox[62pt][l]{{\\footnotesize\\textsf{{p. {} / {count:02}}}}}\\({}\\)\\par\\bigskip",e["page"],e["latex"].as_str().unwrap()).unwrap();
    }
    s.push_str("\\end{document}\n");
    s
}

#[cfg(test)]
mod tests {
    use super::*;
    fn glyph(text: &str, x: f64, y: f64, size: f64) -> G {
        G {
            page_index: 0,
            source_ordinal: 1,
            unicode: text.to_owned(),
            text_origin: pdf_core::TextOrigin::ToUnicode,
            font_resource: Some("F35".to_owned()),
            mcid: None,
            font_size: size,
            writing_mode: pdf_core::WritingMode::Horizontal,
            origin: [x, 792. - y],
            advance: [3., 0.],
            baseline: [1., 0.],
            rotation_bucket: 0,
        }
    }
    #[test]
    fn stroke_partitions_numerator_and_denominator() {
        let top = glyph("x", 12., 10., 10.);
        let bottom = glyph("y", 12., 21., 10.);
        assert_eq!(
            expression(&vec![&top, &bottom], &[[11., 14., 17.]]).0,
            r"\frac{x}{y}"
        );
        assert_eq!(
            expression(&vec![&bottom], &[[11., 14., 17.]]).0,
            r"\overline{y}"
        );
        assert!(expression(&vec![&top], &[[11., 14., 17.]]).1.is_empty());
    }
    #[test]
    fn distinguish_cardinality_and_entailment() {
        let v = glyph("|", 2., 14., 10.);
        let equals = glyph("=", 8., 14., 10.);
        let joined = glyph("=", 3., 14., 10.);
        assert_eq!(expression(&vec![&v, &equals], &[]).0, "|=");
        assert_eq!(expression(&vec![&v, &joined], &[]).0, r"\models");
    }
    #[test]
    fn scriptscript_is_nested_even_when_above_main_baseline() {
        let alpha = glyph("α", 0., 11., 10.);
        let g = glyph("G", 4., 13., 7.);
        let star = glyph("∗", 9., 10., 5.);
        assert_eq!(
            expression(&vec![&alpha, &g, &star], &[]).0,
            r"\alpha _{G^{\ast}}"
        );
    }
    #[test]
    fn zero_width_overlay_is_not_a_standalone_symbol() {
        let slash = glyph("\u{338}", 4., 10., 10.);
        let equals = glyph("=", 4., 10., 10.);
        assert_eq!(expression(&vec![&slash, &equals], &[]).0, r"\ne");
    }
}
