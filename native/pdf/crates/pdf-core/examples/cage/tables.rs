use super::{Rule, Run, Value, end, font, json, mid, provenance, raw, x, y};

struct Grid<'a> {
    cells: Vec<Value>,
    taken: Vec<Vec<bool>>,
    count: usize,
    body_start: usize,
    cuts: Vec<f64>,
    rows: Vec<Run<'a>>,
}
fn spaced(gs: &Run) -> String {
    let mut s = String::new();
    for (i, g) in gs.iter().enumerate() {
        if i > 0 {
            let prev = gs[i - 1];
            if (y(prev) - y(g)).abs() > 5. || x(g) - end(prev) > g.font_size * 0.15 {
                s.push(' ');
            }
        }
        s.push_str(&g.unicode);
    }
    s
}
fn header(s: &str) -> String {
    let mut h = s
        .replace("EMF1 AC", "EMF1AC")
        .replace("EMF1AC", "EM^{F1}_{AC}");
    for suffix in ["RG", "CG", "AC", "GR", "GC"] {
        h = h.replace(&format!("F1{suffix}"), &format!("F1_{{{suffix}}}"));
    }
    h
}
impl Grid<'_> {
    fn push(
        &mut self,
        row_index: usize,
        column: usize,
        height: usize,
        width: usize,
        role: &str,
        gs: &Run,
    ) {
        assert!(!gs.is_empty(), "empty {row_index} {column}");
        for row in &mut self.taken[row_index..row_index + height] {
            for ok in &mut row[column..column + width] {
                assert!(!*ok);
                *ok = true;
            }
        }
        self.count += gs.len();
        let s = raw(gs);
        let mut text = if role == "header" {
            header(&spaced(gs))
        } else {
            s.clone()
        };
        let mut cell = json!({"row":row_index+1,"col":column+1,"rowspan":height,"colspan":width,"role":role,"source":provenance(gs)});
        if role == "metric" {
            let split = gs
                .iter()
                .position(|g| g.font_size < gs[0].font_size * 0.80)
                .unwrap_or(gs.len());
            let (value, delta) = gs.split_at(split);
            let num = raw(&value.to_vec());
            let parse = |s: &str| {
                s.trim_end_matches(['↑', '↓'])
                    .parse::<f64>()
                    .unwrap_or_else(|_| panic!("not numeric {s} at {row_index} {column}"))
            };
            cell["value"] = json!(parse(&num));
            cell["literal"] = json!(num.trim_end_matches(['↑', '↓']));
            cell["bold"] = json!(font(gs[0]) == "F44");
            if let Some(ch @ ('↑' | '↓')) = s.chars().last() {
                cell["direction"] = json!(ch);
            }
            if !delta.is_empty() {
                let d = raw(&delta.to_vec());
                cell["delta"] = json!(parse(&d));
                text = format!("{num} {d}");
            }
            if parse(&num) > 100. {
                cell["flag"] = json!("out-of-range in PDF, retained verbatim");
            }
        } else if role == "label" {
            let mut label = String::new();
            let mut small = false;
            for g in gs {
                let sub = g.font_size < gs[0].font_size * 0.85 && g.unicode != "†";
                if sub != small {
                    label.push_str(if sub { "_{" } else { "}" });
                    small = sub;
                }
                label.push_str(&g.unicode);
            }
            if small {
                label.push('}');
            }
            text = label;
        }
        cell["text"] = json!(text);
        self.cells.push(cell);
    }
    fn band(&mut self, gs: &Run, rs: (usize, usize), cs: (usize, usize), ys: (f64, f64)) {
        let (r, h) = rs;
        let (c, w) = cs;
        let sub = gs
            .iter()
            .copied()
            .filter(|g| {
                self.cuts[c] <= mid(g) && mid(g) < self.cuts[c + w] && y(g) >= ys.0 && y(g) < ys.1
            })
            .collect();
        self.push(r, c, h, w, "header", &sub);
    }
    fn headers(&mut self, id: usize, gs: &Run) {
        let n = self.cuts.len() - 1;
        let h = self.body_start;
        let all = (0., 792.);
        if h == 1 {
            for c in 0..n {
                self.band(gs, (0, 1), (c, 1), all);
            }
            return;
        }
        for c in 0..2 {
            self.band(gs, (0, h), (c, 1), all);
        }
        if matches!(id, 1 | 4) {
            self.band(gs, (0, h), (n - 1, 1), all);
        }
        // Dataset names may wrap over two physical lines. Partition only within
        // their own group; the row-spanning labels are centered on other baselines.
        let split = match id {
            1 => 66.,
            4 => 75.,
            6 => 78.,
            7 => 101.,
            8 => 499.,
            _ => unreachable!(),
        };
        let level = match id {
            4 => 86.,
            6 => 91.,
            7 => 113.,
            _ => split,
        };
        for c in (2..n - 1).step_by(4) {
            if id == 1 {
                // The dataset labels overhang their numerical columns. Separate them
                // at whitespace in the header itself, never in the data rows.
                let mut groups: Vec<Run> = vec![];
                for g in gs.iter().copied().filter(|g| y(g) < split) {
                    if groups
                        .last()
                        .is_none_or(|v| x(g) - end(v[v.len() - 1]) > g.font_size * 0.7)
                    {
                        groups.push(vec![]);
                    }
                    groups.last_mut().unwrap().push(g);
                }
                assert_eq!(groups.len(), 3);
                self.push(0, c, 1, 4, "header", &groups[(c - 2) / 4]);
            } else {
                self.band(gs, (0, 1), (c, 4), (0., split));
            }
            if h == 3 {
                self.band(gs, (1, 1), (c, 2), (split, level));
                self.band(gs, (1, 1), (c + 2, 1), (split, level));
                self.band(gs, (1, 2), (c + 3, 1), (split, 792.));
            }
            for col in c..c + if h == 3 { 3 } else { 4 } {
                self.band(gs, (h - 1, 1), (col, 1), (level, 792.));
            }
        }
    }
    fn data(&mut self, labels: usize, grouped: bool) {
        let n = self.cuts.len() - 1;
        for i in 0..self.rows.len() {
            let r = self.body_start + i;
            let gs = self.rows[i].clone();
            if !gs.iter().any(|g| mid(g) > self.cuts[n - 1]) {
                self.push(r, 0, 1, n, "section", &gs);
                continue;
            }
            let merged = labels == 3 && raw(&gs).contains("End-to-end");
            for c in usize::from(grouped)..n {
                if merged && c == 2 {
                    continue;
                }
                let w = if merged && c == 1 { 2 } else { 1 };
                let part = gs
                    .iter()
                    .copied()
                    .filter(|g| mid(g) >= self.cuts[c] && mid(g) < self.cuts[c + w])
                    .collect();
                self.push(
                    r,
                    c,
                    1,
                    w,
                    if c < labels { "label" } else { "metric" },
                    &part,
                );
            }
        }
    }
}

// Use full-width strokes for group extents, not dashed rules crossing the
// CAGE row, background rectangles, or the axes of the chart on page seven.
fn grid(
    id: usize,
    zone: RuleBox,
    gs: &Run,
    rules: &[Rule],
    prefix: &[f64],
    metrics: usize,
    h: usize,
) -> Value {
    let [left, top, right, bottom] = zone;
    let mut lines: Vec<_> = rules
        .iter()
        .filter(|[x0, y, x1]| {
            (x0 - left).abs() < 2. && (x1 - right).abs() < 2. && *y > top && *y < bottom
        })
        .collect();
    lines.sort_by(|a, b| a[1].total_cmp(&b[1]));
    let top = lines[0][1];
    let start = lines[1][1];
    let bottom = lines.last().unwrap()[1];
    let inside: Run = gs
        .iter()
        .copied()
        .filter(|g| mid(g) > left && mid(g) < right && y(g) > top && y(g) < bottom)
        .collect();
    let head = inside.iter().copied().filter(|g| y(g) < start).collect();
    let grouped = matches!(id, 1 | 4 | 6 | 7 | 8);
    let mut content: Run = inside
        .iter()
        .copied()
        .filter(|g| y(g) >= start && (!grouped || mid(g) >= prefix[0]))
        .collect();
    content.sort_by(|a, b| y(a).total_cmp(&y(b)));
    let mut rows: Vec<Run> = vec![];
    for g in content {
        if rows.last().is_none_or(|row| y(g) - y(row[0]) > 4.) {
            rows.push(vec![]);
        }
        rows.last_mut().unwrap().push(g);
    }
    for row in &mut rows {
        row.sort_by_key(|g| g.source_ordinal);
    }
    // Learn the score column centers from the first complete data line.
    let begin = *prefix.last().unwrap();
    let sample = rows
        .iter()
        .find(|row| row.iter().any(|g| mid(g) > begin && g.unicode == "."))
        .unwrap();
    let mut spans: Vec<(f64, f64)> = vec![];
    for g in sample.iter().filter(|g| mid(g) > begin) {
        if let Some(last) = spans.last_mut()
            && x(g) - last.1 < 3.
        {
            last.1 = end(g);
        } else {
            spans.push((x(g), end(g)));
        }
    }
    assert_eq!(spans.len(), metrics, "table {id}");
    let mut cuts = vec![left];
    cuts.extend_from_slice(prefix);
    for pair in spans.windows(2) {
        cuts.push(f64::midpoint(pair[0].1, pair[1].0));
    }
    cuts.push(right);
    let n = cuts.len() - 1;
    let mut grid = Grid {
        cells: vec![],
        count: 0,
        taken: vec![vec![false; n]; rows.len() + h],
        body_start: h,
        cuts,
        rows,
    };
    grid.headers(id, &head);
    if grouped {
        for pair in lines[1..].windows(2) {
            let in_band = |v: f64| v > pair[0][1] && v < pair[1][1];
            let ids: Vec<_> = grid
                .rows
                .iter()
                .enumerate()
                .filter(|(_, row)| in_band(y(row[0])))
                .map(|(i, _)| i)
                .collect();
            let group = inside
                .iter()
                .copied()
                .filter(|g| mid(g) < prefix[0] && in_band(y(g)))
                .collect();
            grid.push(ids[0] + h, 0, ids.len(), 1, "group", &group);
        }
    }
    grid.data(prefix.len(), grouped);
    assert_eq!(grid.count, inside.len(), "missing glyphs at table {id}");
    assert!(grid.taken.iter().flatten().all(|b| *b));
    grid.cells
        .sort_by_key(|c| (c["row"].as_u64(), c["col"].as_u64()));
    json!({"id":id,"bbox":[left,top,right,bottom],"rows":grid.taken.len(),"cols":n,"header_rows":h,"cells":grid.cells,"x_boundaries":grid.cuts})
}
use super::RuleBox;
pub fn extract(pages: &[Run], rules: &[Vec<Rule>], text: &str) -> Vec<Value> {
    // Coarse search regions, stub gutters, metric count, header levels, caption lines.
    type Region = (usize, RuleBox, &'static [f64], usize, usize, usize);
    let profile: [Region; 8] = [
        (5, [53., 50., 560., 340.], &[103., 140.], 13, 2, 3),
        (7, [56., 230., 291., 420.], &[139.], 4, 1, 4),
        (7, [320., 50., 557., 130.], &[416.], 3, 1, 5),
        (11, [76., 50., 536., 380.], &[104., 147.], 13, 3, 3),
        (12, [319., 50., 558., 355.], &[377., 395., 438.], 4, 1, 7),
        (13, [75., 50., 537., 373.], &[104., 151.], 12, 3, 1),
        (14, [66., 70., 546., 416.], &[103., 150.], 12, 3, 1),
        (14, [72., 480., 540., 650.], &[130., 197.], 8, 2, 2),
    ];
    profile
        .iter()
        .enumerate()
        .map(|(i, &(p, area, labels, m, h, len))| {
            let id = i + 1;
            eprintln!("table {id}");
            let mut t = grid(id, area, &pages[p - 1], &rules[p - 1], labels, m, h);
            let k = format!("Table {id}:");
            let begin = text.find(&k).expect("missing caption");
            t["caption"] = json!(
                text[begin..]
                    .lines()
                    .take(len)
                    .collect::<Vec<_>>()
                    .join("\n")
            );
            t["page"] = json!(p);
            t
        })
        .collect()
}
