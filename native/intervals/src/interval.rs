use super::*;

#[path = "competition.rs"]
pub(super) mod competition;

struct Proposal {
    line: usize,
    a: usize,
    b: usize,
    features: [f32; PAIR],
    raw: f32,
    score: f32,
}

/// Cover ambiguous endpoints more widely. Boundary positions are not gold spans.
fn endpoints(scores: &[f32]) -> Vec<usize> {
    let n = scores.len();
    let mut order: Vec<_> = (0..n).collect();
    order.sort_unstable_by(|a, b| scores[*b].total_cmp(&scores[*a]).then(a.cmp(b)));
    let top = scores[order[0]];
    let tied = order
        .iter()
        .take_while(|&&i| scores[i] >= top - 2.6)
        .count();
    let budget = (5 + tied + (n as f32).sqrt() as usize).min(42);
    order.truncate(budget);
    order
}

impl State<'_> {
    fn attributes(&self, a: usize, b: usize, left: &[f32], right: &[f32]) -> [f32; PAIR] {
        let words = &self.line.words;
        let first = &words[a];
        let last = &words[b];
        let size = (b - a + 1) as f32;
        let event = self.line.clause[a];
        let edge = &self.line.events[event];
        let w = &words[a..=b];
        let count = |test: fn(&Word) -> bool| w.iter().filter(|word| test(word)).count() as f32;
        let mut row = [0.; PAIR];
        row[..18].copy_from_slice(&self.common);
        row[18..23].copy_from_slice(&self.event_features[event]);
        row[23..].copy_from_slice(&[
            left[a],
            right[b],
            left[a] + right[b],
            left[a].min(right[b]),
            left[a].max(right[b]),
            size,
            first.kind as f32,
            last.kind as f32,
            if a > 0 { words[a - 1].kind as f32 } else { 0. },
            words.get(b + 1).map_or(0., |w| w.kind as f32),
            if a > 0 { words[a - 1].prep as f32 } else { 0. },
            first.break_at as f32,
            words.get(b + 1).map_or(3., |w| w.break_at as f32),
            count(Word::name) / size,
            count(Word::number) / size,
            count(Word::verb),
            self.positions[a..=b].iter().filter(|&&i| i > 0).count() as f32,
            bit(self.positions[a] > 0),
            bit(self.positions[b] > 0),
            self.before[a] as f32,
            self.after[b] as f32,
            (self.line.clause[b] - event) as f32,
            bit(edge.entities.contains(&(a, b + 1))),
            bit(edge
                .predicate
                .iter()
                .any(|&i| i > b && self.positions[i] > 0)),
            bit(edge
                .predicate
                .iter()
                .any(|&i| i < a && self.positions[i] > 0)),
            bit(a == edge.from),
            bit(b + 1 == edge.until),
            count(Word::negative),
            bit(self.common[0] == 1. && first.name()),
            bit(self.common[0] == 2. && w.iter().any(Word::number)),
            bit(self.common[0] == 3. && first.name()),
            bit(self.common[0] == 3. && w.iter().all(Word::number)),
            bit(self.common[0] == 4. && first.number()),
            bit(self.common[1] == 2. && w.iter().any(|w| w.kind == 2)),
            self.positions[a.saturating_sub(4)..a]
                .iter()
                .filter(|&&p| p > 0)
                .count() as f32,
            self.positions[b + 1..(b + 5).min(words.len())]
                .iter()
                .filter(|&&p| p > 0)
                .count() as f32,
            bit(a > 0 && self.positions[a - 1] == 1),
            bit(self.positions.get(b + 1) == Some(&1)),
            bit(a == 0),
            bit(b + 1 == words.len()),
            first.frequency as f32,
            last.frequency as f32,
        ]);
        row
    }
}

impl Engine {
    fn propose(&self, doc: &Passage, q: &Question) -> Vec<Proposal> {
        let ranked = doc.select(q);
        let mut proposals = Vec::new();
        for (rank, &(idx, weight)) in ranked.iter().enumerate() {
            let line = &doc.lines[idx];
            let state = State::new(line, q, rank, weight, ranked[0].1);
            let mut left = Vec::with_capacity(line.words.len());
            let mut right = Vec::with_capacity(line.words.len());
            for i in 0..line.words.len() {
                let row = state.token(i, q);
                left.push(self.start.score(&row));
                right.push(self.end.score(&row));
            }
            let starts = endpoints(&left);
            let ends = endpoints(&right);
            // Pair boundaries within the sentence, including multi-clause
            // intervals. Keep clause and entity extents as competing proposals.
            let mut pairs = vec![];
            for &a in &starts {
                for &b in &ends {
                    if a <= b {
                        pairs.push((a, b));
                    }
                }
                pairs.push((a, a));
            }
            for event in &line.events {
                pairs.push((event.from, event.until - 1));
                pairs.extend(event.entities.iter().map(|&(a, z)| (a, z - 1)));
            }
            pairs.push((0, line.words.len() - 1));
            pairs.sort_unstable();
            pairs.dedup();
            let mut candidates: Vec<_> = pairs
                .into_iter()
                .map(|(a, b)| {
                    let raw = left[a] + right[b];
                    (raw, a, b)
                })
                .collect();
            candidates.sort_unstable_by(|x, y| {
                y.0.total_cmp(&x.0).then(x.1.cmp(&y.1)).then(x.2.cmp(&y.2))
            });
            let high = candidates[0].0;
            let close = candidates.iter().take_while(|v| v.0 >= high - 3.0).count();
            let limit = (10 + 2 * close).min(96);
            for (i, (raw, a, b)) in candidates.into_iter().enumerate() {
                let structural = (a == 0 && b + 1 == line.words.len())
                    || (line.events[line.clause[a]].from == a
                        && line.events[line.clause[a]].until == b + 1);
                if i >= limit && !structural {
                    continue;
                }
                let features = state.attributes(a, b, &left, &right);
                proposals.push(Proposal {
                    line: idx,
                    a,
                    b,
                    features,
                    raw,
                    score: 0.,
                });
            }
        }
        // The global budget grows with the number of plausible interpretations.
        proposals.sort_by(|x, y| y.raw.total_cmp(&x.raw));
        if let Some(top) = proposals.first() {
            let close = proposals
                .iter()
                .take_while(|p| p.raw >= top.raw - 3.5)
                .count();
            let limit = (32 + close + ranked.len() * 6).min(320);
            let mut included = HashSet::new();
            let mut remaining = limit;
            proposals.retain(|p| {
                let novel = included.insert(p.line);
                let event = &doc.lines[p.line];
                let clause = &event.events[event.clause[p.a]];
                let long = p.b - p.a >= 12 && clause.from == p.a && clause.until == p.b + 1;
                if remaining > 0 {
                    remaining -= 1;
                    true
                } else {
                    novel || long
                }
            });
        }
        for p in &mut proposals {
            p.score = self.rank.score(&p.features);
        }
        proposals.sort_by(|x, y| y.score.total_cmp(&x.score));
        proposals
    }

    fn confidence(&self, proposals: &[Proposal]) -> [f32; GATE] {
        let best = &proposals[0];
        let next = proposals.get(1).map_or(-30., |p| p.score);
        let disjoint = proposals
            .iter()
            .skip(1)
            .find(|p| p.line != best.line || p.b < best.a || p.a > best.b);
        let other = proposals.iter().skip(1).find(|p| p.line != best.line);
        let mut row = [0.; GATE];
        row[..PAIR].copy_from_slice(&best.features);
        row[PAIR..].copy_from_slice(&[
            best.score,
            best.score - next,
            best.score - disjoint.map_or(-30., |p| p.score),
            best.score - other.map_or(-30., |p| p.score),
            proposals
                .iter()
                .take_while(|p| p.score >= best.score - 1.5)
                .count() as f32,
            proposals
                .iter()
                .take(10)
                .filter(|p| p.line == best.line)
                .count() as f32,
            proposals.len() as f32,
        ]);
        row
    }
}

fn trace(doc: &Passage, p: &Proposal) -> Trace {
    let s = &doc.lines[p.line];
    (
        s.block,
        s.offset + p.a,
        s.offset + p.b,
        s.offset,
        s.offset + s.words.len() - 1,
    )
}

pub(super) fn training(engine: &Engine, doc: &Passage, query: Query, gate: bool) -> Vec<f32> {
    let proposals = engine.propose(doc, &query.into());
    let mut data = vec![];
    for p in &proposals {
        let (_, a, b, _, _) = trace(doc, p);
        data.extend([a as f32, b as f32]);
        if gate {
            data.extend(engine.confidence(&proposals));
            break;
        }
        data.extend(p.features);
    }
    data
}

pub(super) fn infer(
    engine: &Engine,
    doc: &Passage,
    query: Query,
    inspect: bool,
) -> super::ResultRow {
    let proposals = engine.propose(doc, &query.into());
    if proposals.is_empty() {
        return (None, -100., 0, vec![]);
    }
    let support = engine.gate.score(&engine.confidence(&proposals));
    let all = if inspect {
        proposals.iter().map(|p| trace(doc, p)).collect()
    } else {
        vec![]
    };
    (
        Some(trace(doc, &proposals[0])),
        support - engine.cutoff,
        proposals.len(),
        all,
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn ties_receive_more_room() {
        let ties = [1.; 80];
        let mut sharp = [-50.; 80];
        sharp[3] = 1.;
        assert!(endpoints(&ties).len() > endpoints(&sharp).len());
        assert_eq!(endpoints(&sharp)[0], 3);
    }
}
