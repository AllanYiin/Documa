//! Compare spans within one question, then separately test support for the winner.
use super::*;
use serde_json::Value;

const FINALISTS: usize = 16;
const RANK: usize = PAIR + 35;
const SUPPORT: usize = RANK + 10;

#[pyclass(frozen)]
pub(crate) struct Competition {
    screen: Engine,
    absolute: Forest,
    rank: Forest,
    support: Forest,
    cutoff: f32,
}

struct Finalist<'a> {
    span: &'a Proposal,
    row: [f32; RANK],
    score: f32,
    contradiction: bool,
}

fn same_answer(doc: &Passage, x: &Proposal, y: &Proposal) -> bool {
    x.b - x.a == y.b - y.a
        && doc.lines[x.line].words[x.a..=x.b]
            .iter()
            .zip(&doc.lines[y.line].words[y.a..=y.b])
            .all(|(a, b)| a.form == b.form)
}

fn rival(x: &Proposal, y: &Proposal) -> bool {
    x.line != y.line || x.b < y.a || y.b < x.a
}

fn conditional(s: &str) -> bool {
    matches!(s, "if" | "unless" | "would" | "might" | "could")
}

// A repeated assertion with a different filling for the same slot is ambiguous,
// even when position or sentence popularity gives one of the values a large lead.
fn conflicting_slot(doc: &Passage, best: &Proposal, pool: &[Proposal]) -> bool {
    let words = &doc.lines[best.line].words;
    let suffix = &words[best.b + 1..];
    if best.a + suffix.len() < 2 {
        return false;
    }
    pool.iter().any(|other| {
        if other.line == best.line || other.a != best.a {
            return false;
        }
        let right = &doc.lines[other.line].words;
        let rest = &right[other.b + 1..];
        suffix.len() == rest.len()
            && !same_answer(doc, best, other)
            && words[..best.a]
                .iter()
                .chain(suffix)
                .zip(right[..other.a].iter().chain(rest))
                .all(|(a, b)| a.form == b.form)
    })
}

// Each entry is shared by competing spans in the same sentence.
struct Alignment {
    positions: Vec<Option<usize>>,
    aliases: Vec<bool>,
    copied: Vec<bool>,
    missing_number: bool,
}

impl Alignment {
    fn new(words: &[Word], q: &Question) -> Self {
        Self {
            positions: words
                .iter()
                .map(|w| q.positions.get(&w.root).copied())
                .collect(),
            aliases: words.iter().map(|w| q.aliases.contains(&w.root)).collect(),
            copied: words.iter().map(|w| q.surface.contains(&w.form)).collect(),
            missing_number: q.surface.iter().any(|s| {
                s.starts_with(|c: char| c.is_ascii_digit()) && !words.iter().any(|w| &w.form == s)
            }),
        }
    }
}

impl Competition {
    fn finalists<'a>(
        &self,
        doc: &Passage,
        q: &Question,
        pool: &'a [Proposal],
    ) -> Vec<Finalist<'a>> {
        let limit = (pool.len() / 4).clamp(1, FINALISTS);
        let mut result = Vec::with_capacity(limit);
        let mut alignments = HashMap::new();
        let conditional_query = q.surface.iter().any(|s| conditional(s));
        let needs_argument = q.positions.keys().any(|s| !q.verbs.contains(s));
        for (rank, p) in pool.iter().take(limit).enumerate() {
            let line = &doc.lines[p.line];
            let words = &line.words;
            let event = &line.events[line.clause[p.a]];
            let aligned = alignments
                .entry(p.line)
                .or_insert_with(|| Alignment::new(words, q));
            // Only words OUTSIDE the proposed answer can independently ground the
            // question. Distinguish a copied question term from a supporting anchor.
            let mut matched = HashSet::new();
            let mut near = 0.;
            let mut names = 0;
            let mut predicates = 0;
            let mut first = 0;
            let mut last = 0;
            let mut entity_left = false;
            let mut entity_right = false;
            let mut verbal_left = false;
            let mut verbal_right = false;
            let mut same_clause = 0;
            let missing_number = aligned.missing_number;
            let mut alias = 0;
            let mut overlap = 0;
            let mut focus_distance = 100;
            let mut action_distance = 100;
            let mut head_inside = false;
            let mut nearest_left = 100;
            let mut nearest_right = 100;
            let mut clause_pairs = 0;
            let mut previous = 0;
            for (i, w) in words.iter().enumerate() {
                let inside = (p.a..=p.b).contains(&i);
                if inside {
                    overlap += usize::from(aligned.copied[i]);
                    head_inside |= aligned.positions[i] == Some(1);
                    continue;
                }
                if let Some(pos) = &aligned.positions[i] {
                    let in_event = (event.from..event.until).contains(&i);
                    let name = q.names.contains(&w.root);
                    let verb = q.verbs.contains(&w.root);
                    let distance = i.abs_diff(p.a).min(i.abs_diff(p.b));
                    if *pos == 1 {
                        focus_distance = focus_distance.min(distance);
                    }
                    if verb {
                        action_distance = action_distance.min(distance);
                    }
                    if i < p.a {
                        nearest_left = distance;
                    } else {
                        nearest_right = nearest_right.min(distance);
                    }
                    if in_event {
                        clause_pairs += usize::from(previous > 0 && previous + 1 == *pos);
                        previous = *pos;
                    }
                    if matched.insert(pos) {
                        names += usize::from(name);
                        predicates += usize::from(verb);
                    }
                    same_clause += usize::from(in_event);
                    entity_left |= name && i < p.a;
                    entity_right |= name && i > p.b;
                    verbal_left |= verb && i < p.a;
                    verbal_right |= verb && i > p.b;
                    if i < p.a {
                        first = *pos;
                    } else if last == 0 {
                        last = *pos;
                    }
                    near += 1. / (i.abs_diff(p.a).min(i.abs_diff(p.b)) as f32);
                } else if aligned.aliases[i] {
                    alias += 1;
                }
            }
            let mismatch = event.negative != q.neg;
            let predicate_here = event
                .predicate
                .iter()
                .any(|&i| q.verbs.contains(&words[i].root));
            let hypothetical = words[event.from..event.until]
                .iter()
                .any(|w| conditional(&w.form));
            let repeat = pool
                .iter()
                .take(limit)
                .filter(|x| rival(p, x) && same_answer(doc, p, x))
                .count();
            let mut row = [0.; RANK];
            row[..PAIR].copy_from_slice(&p.features);
            row[PAIR..].copy_from_slice(&[
                p.score,
                pool[0].score - p.score,
                rank as f32,
                matched.len() as f32 / q.positions.len().max(1) as f32,
                q.positions.len().saturating_sub(matched.len()) as f32,
                names as f32,
                q.names.len().saturating_sub(names) as f32,
                predicates as f32,
                q.verbs.len().saturating_sub(predicates) as f32,
                bit(entity_left),
                bit(entity_right),
                bit(verbal_left),
                bit(verbal_right),
                same_clause as f32,
                near,
                first as f32,
                last as f32,
                alias as f32,
                overlap as f32 / (p.b - p.a + 1) as f32,
                bit(mismatch && predicate_here),
                bit(missing_number),
                bit(hypothetical),
                bit(words[p.a].name()
                    && p.a > 0
                    && words[p.a - 1].name()
                    && words[p.a].break_at == 0),
                bit(words[p.b].name()
                    && words
                        .get(p.b + 1)
                        .is_some_and(|w| w.name() && w.break_at == 0)),
                repeat as f32,
                self.absolute.score(&p.features),
                focus_distance as f32,
                action_distance as f32,
                bit(head_inside),
                nearest_left as f32,
                nearest_right as f32,
                clause_pairs as f32,
                bit(first > 0 && first + 1 == last),
                bit(first == q.length && last == 0),
                bit(words[p.a..=p.b].iter().any(|w| w.kind == 2)),
            ]);
            let score = self.rank.score(&row);
            result.push(Finalist {
                span: p,
                row,
                score,
                contradiction: missing_number
                    || (needs_argument && matched.len() == predicates && alias == 0)
                    || (mismatch && predicate_here && line.clause[p.a] == line.clause[p.b])
                    || (hypothetical && !conditional_query),
            });
        }
        result
    }

    fn support_row(&self, doc: &Passage, candidates: &[Finalist], count: usize) -> [f32; SUPPORT] {
        let winner = &candidates[0];
        let mut row = [0.; SUPPORT];
        row[..RANK].copy_from_slice(&winner.row);
        let mut competing = None;
        let mut other = None;
        let mut repeat = None;
        let mut mass = 0.;
        let mut consensus = 0.;
        for item in candidates {
            let weight = (item.score - winner.score).exp();
            mass += weight;
            if same_answer(doc, winner.span, item.span) {
                consensus += weight;
                if rival(winner.span, item.span) {
                    repeat.get_or_insert(item.score);
                }
            } else if rival(winner.span, item.span) {
                competing.get_or_insert(item.score);
                if item.span.line != winner.span.line {
                    other.get_or_insert(item.score);
                }
            }
        }
        let gap = |s: Option<f32>| winner.score - s.unwrap_or(-30.);
        row[RANK..].copy_from_slice(&[
            winner.score,
            gap(candidates.get(1).map(|v| v.score)),
            gap(competing),
            gap(other),
            gap(repeat),
            consensus / mass,
            1. / mass,
            count as f32,
            candidates
                .iter()
                .filter(|c| c.score >= winner.score - 1.)
                .count() as f32,
            bit(winner.contradiction),
        ]);
        row
    }
}

#[pymethods]
impl Competition {
    #[new]
    fn new(endpoints: &str, profile: &str) -> PyResult<Self> {
        let data: Value = serde_json::from_str(profile)
            .map_err(|_| PyValueError::new_err("Invalid ranking profile"))?;
        if data["version"] != 1 || !data["screen"].is_array() {
            return Err(PyValueError::new_err(
                "Expected a version 1 ranking profile",
            ));
        }
        let mut screen = Engine::new(endpoints)?;
        let absolute = std::mem::replace(&mut screen.rank, Forest::parse(&data["screen"], PAIR)?);
        Ok(Self {
            screen,
            absolute,
            rank: Forest::parse(&data["rank"], RANK)?,
            support: Forest::parse(&data["support"], SUPPORT)?,
            cutoff: data["cutoff"].as_f64().unwrap_or(f64::INFINITY) as f32,
        })
    }

    fn training<'py>(
        &self,
        py: Python<'py>,
        doc: &Passage,
        query: Query,
        support: bool,
    ) -> (usize, Bound<'py, PyBytes>) {
        let q = query.into();
        let pool = self.screen.propose(doc, &q);
        let mut finalists = self.finalists(doc, &q, &pool);
        let mut rows = vec![];
        if support {
            finalists.sort_by(|a, b| b.score.total_cmp(&a.score));
        }
        for f in &finalists {
            let (_, a, b, _, _) = trace(doc, f.span);
            rows.extend([a as f32, b as f32]);
            if support {
                rows.extend(self.support_row(doc, &finalists, pool.len()));
                break;
            }
            rows.extend(f.row);
        }
        (if support { SUPPORT } else { RANK }, bytes(py, &rows))
    }

    fn infer(&self, py: Python<'_>, doc: &Passage, query: Query, inspect: bool) -> ResultRow {
        py.allow_threads(|| {
            let q = query.into();
            let pool = self.screen.propose(doc, &q);
            if pool.is_empty() {
                return (None, -100., 0, vec![]);
            }
            let mut finalists = self.finalists(doc, &q, &pool);
            finalists.sort_by(|a, b| b.score.total_cmp(&a.score));
            let best = &finalists[0];
            let margin = if best.contradiction || conflicting_slot(doc, best.span, &pool) {
                -100.
            } else {
                self.support
                    .score(&self.support_row(doc, &finalists, pool.len()))
                    - self.cutoff
            };
            let all = if inspect {
                finalists
                    .iter()
                    .map(|f| f.span)
                    .chain(pool.iter().skip(finalists.len()))
                    .map(|s| trace(doc, s))
                    .collect()
            } else {
                vec![]
            };
            (Some(trace(doc, best.span)), margin, pool.len(), all)
        })
    }
}
