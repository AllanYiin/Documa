//! Lexical event postings, boundary scoring, dynamic span assembly, and ranking.
mod forest;
mod interval;
use forest::Forest;
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyBytes;
use std::cmp::Reverse;
use std::collections::{HashMap, HashSet};

type Input = (String, String, u8, u8, u16, u8, u8);
type Query = (
    Vec<String>,
    HashSet<String>,
    HashSet<String>,
    HashSet<String>,
    HashSet<String>,
    u8,
    u8,
    bool,
    u8,
);
type Trace = (usize, usize, usize, usize, usize);
type ResultRow = (Option<Trace>, f32, usize, Vec<Trace>);
const TOKEN: usize = 55;
const PAIR: usize = 65;
const GATE: usize = PAIR + 7;
const MAX_SENTENCE: usize = 384;
const MAX_SENTENCES: usize = 48;

fn bit(value: bool) -> f32 {
    u8::from(value) as f32
}

struct Word {
    form: String,
    root: String,
    kind: u8,
    prep: u8,
    frequency: u16,
    flags: u8,
    break_at: u8,
}
impl Word {
    fn name(&self) -> bool {
        matches!(self.kind, 11 | 12)
    }
    fn number(&self) -> bool {
        matches!(self.kind, 1..=3)
    }
    fn negative(&self) -> bool {
        self.flags & 1 != 0
    }
    fn content(&self) -> bool {
        self.flags & 2 != 0
    }
    fn verb(&self) -> bool {
        matches!(self.kind, 5 | 13)
    }
}

#[derive(Default)]
struct Event {
    from: usize,
    until: usize,
    predicate: Vec<usize>,
    entities: Vec<(usize, usize)>,
    negative: bool,
}
struct Sentence {
    block: usize,
    offset: usize,
    words: Vec<Word>,
    events: Vec<Event>,
    clause: Vec<usize>,
    entities: HashSet<String>,
}
impl Sentence {
    fn new(block: usize, offset: usize, words: Vec<Word>) -> Self {
        let mut events: Vec<Event> = vec![];
        let mut clause = Vec::with_capacity(words.len());
        let mut entities = HashSet::new();
        for (i, w) in words.iter().enumerate() {
            if i == 0 || w.break_at >= 2 {
                events.push(Event {
                    from: i,
                    ..Event::default()
                });
            }
            clause.push(events.len() - 1);
            let e = events.last_mut().unwrap();
            e.until = i + 1;
            e.negative |= w.negative();
            if w.verb() {
                e.predicate.push(i);
            }
            if w.name() {
                entities.insert(w.root.clone());
                match e.entities.last_mut() {
                    Some(last) if last.1 == i && w.break_at == 0 => last.1 += 1,
                    _ => e.entities.push((i, i + 1)),
                }
            }
        }
        Self {
            block,
            offset,
            words,
            events,
            clause,
            entities,
        }
    }
}

#[pyclass(frozen)]
struct Passage {
    lines: Vec<Sentence>,
    postings: HashMap<String, Vec<usize>>,
    relations: HashMap<(String, String), Vec<usize>>,
}

#[pymethods]
impl Passage {
    #[new]
    fn new(blocks: Vec<Vec<Input>>) -> Self {
        let mut lines = vec![];
        let mut postings: HashMap<String, Vec<usize>> = HashMap::new();
        for (block, input) in blocks.into_iter().enumerate() {
            let mut current = vec![];
            let mut offset = 0;
            for (index, (form, root, kind, prep, frequency, flags, break_at)) in
                input.into_iter().enumerate()
            {
                if !current.is_empty() && (break_at >= 3 || current.len() == MAX_SENTENCE) {
                    lines.push(Sentence::new(block, offset, std::mem::take(&mut current)));
                    offset = index;
                }
                let w = Word {
                    form,
                    root,
                    kind,
                    prep,
                    frequency,
                    flags,
                    break_at,
                };
                if w.content() {
                    let entries = postings.entry(w.root.clone()).or_default();
                    if entries.last() != Some(&lines.len()) {
                        entries.push(lines.len());
                    }
                }
                current.push(w);
            }
            if !current.is_empty() {
                lines.push(Sentence::new(block, offset, current));
            }
        }
        // Both ends must have occurred in the same clause. Do not infer
        // relations from names in different clauses or from lexical frequency.
        let mut relations: HashMap<(String, String), Vec<usize>> = HashMap::new();
        for (id, line) in lines.iter().enumerate() {
            for event in &line.events {
                for &v in &event.predicate {
                    if !line.words[v].content() {
                        continue;
                    }
                    for &(start, end) in &event.entities {
                        if start.abs_diff(v) > 16 {
                            continue;
                        }
                        for name in &line.words[start..end] {
                            let posting = relations
                                .entry((name.root.clone(), line.words[v].root.clone()))
                                .or_default();
                            if posting.last() != Some(&id) {
                                posting.push(id);
                            }
                        }
                    }
                }
            }
        }
        Self {
            lines,
            postings,
            relations,
        }
    }
}

struct Question {
    positions: HashMap<String, usize>,
    surface: HashSet<String>,
    aliases: HashSet<String>,
    names: HashSet<String>,
    verbs: HashSet<String>,
    kind: u8,
    head: u8,
    neg: bool,
    prep: u8,
    length: usize,
}
impl From<Query> for Question {
    fn from((ordered, surface, aliases, names, verbs, kind, head, neg, prep): Query) -> Self {
        let length = ordered.len();
        let positions = ordered
            .into_iter()
            .enumerate()
            .rev()
            .map(|(i, v)| (v, i + 1))
            .collect();
        Self {
            positions,
            surface,
            aliases,
            names,
            verbs,
            kind,
            head,
            neg,
            prep,
            length,
        }
    }
}
impl Passage {
    fn select(&self, q: &Question) -> Vec<(usize, f32)> {
        let mut scores = HashMap::<usize, u32>::new();
        for term in q
            .positions
            .keys()
            .chain(q.aliases.iter().filter(|t| !q.positions.contains_key(*t)))
        {
            if let Some(hits) = self.postings.get(term) {
                let weight = if q.names.contains(term) {
                    16
                } else if q.verbs.contains(term) {
                    13
                } else if q.positions.contains_key(term) {
                    10
                } else {
                    4
                };
                for &i in hits {
                    *scores.entry(i).or_default() += weight;
                }
            }
        }
        for name in &q.names {
            for verb in &q.verbs {
                if let Some(ids) = self.relations.get(&(name.clone(), verb.clone())) {
                    for &i in ids {
                        *scores.entry(i).or_default() += 7;
                    }
                }
            }
        }
        // Let repeated entity and pronoun mentions pull in nearby event evidence.
        let mut adjacent = vec![];
        for (&i, &value) in &scores {
            let s = &self.lines[i];
            if let Some(next) = self.lines.get(i + 1) {
                if s.block == next.block
                    && (next.words.iter().take(4).any(|w| w.kind == 7)
                        || s.entities.intersection(&next.entities).next().is_some())
                {
                    adjacent.push((i + 1, value / 3));
                }
            }
        }
        for (i, v) in adjacent {
            *scores.entry(i).or_default() += v;
        }
        let mut ranked: Vec<_> = scores.into_iter().collect();
        ranked.sort_unstable_by_key(|&(i, v)| (Reverse(v), i));
        if ranked.is_empty() {
            return vec![];
        }
        let high = ranked[0].1;
        let close = ranked.iter().take_while(|(_, v)| v * 4 >= high * 3).count();
        let budget = (4 + 2 * close + q.positions.len()).min(MAX_SENTENCES);
        ranked
            .into_iter()
            .enumerate()
            .take(budget)
            .take_while(|(rank, (_, v))| *rank < 4 || *v * 5 >= high)
            .map(|(_, (i, v))| (i, v as f32 / 10.))
            .collect()
    }
}

struct State<'a> {
    line: &'a Sentence,
    positions: Vec<usize>,
    flags: Vec<f32>,
    before: Vec<usize>,
    after: Vec<usize>,
    common: [f32; 18],
    event_features: Vec<[f32; 5]>,
}

impl<'a> State<'a> {
    fn new(line: &'a Sentence, q: &Question, rank: usize, weight: f32, high: f32) -> Self {
        let n = line.words.len();
        let mut positions = Vec::with_capacity(n);
        let mut flags = Vec::with_capacity(n);
        let mut before = vec![0; n];
        let mut after = vec![0; n];
        let mut matched = HashSet::new();
        let mut alias = 0;
        let mut adjacent = 0;
        let mut pairs = 0;
        let mut last = 0;
        let mut previous = 0;
        for (i, w) in line.words.iter().enumerate() {
            let pos = q.positions.get(&w.root).copied().unwrap_or(0);
            flags.push(bit(q.surface.contains(&w.form)));
            before[i] = (i + 100 - last).min(20);
            positions.push(pos);
            if pos > 0 {
                matched.insert(pos);
                if previous != 0 && pos == previous + 1 {
                    pairs += 1;
                }
                previous = pos;
                if i + 99 == last {
                    adjacent += 1;
                }
                last = i + 100;
            } else if q.aliases.contains(&w.root) {
                alias += 1;
            }
        }
        last = n + 100;
        for i in (0..n).rev() {
            after[i] = (last - i).min(20);
            if positions[i] > 0 {
                last = i;
            }
        }
        let missing_names = q
            .names
            .iter()
            .filter(|name| !line.words.iter().any(|w| w.root == **name))
            .count();
        let events = line
            .events
            .iter()
            .map(|e| {
                let pred = e.predicate.iter().any(|&i| positions[i] > 0);
                let subject = e.entities.iter().any(|&(a, b)| {
                    e.predicate.first().is_some_and(|p| b <= *p)
                        && positions[a..b].iter().any(|&p| p > 0)
                });
                let object = e.entities.iter().any(|&(a, b)| {
                    e.predicate.last().is_some_and(|p| a > *p)
                        && positions[a..b].iter().any(|&p| p > 0)
                });
                [
                    bit(pred),
                    bit(subject),
                    bit(object),
                    bit(e.negative != q.neg),
                    positions[e.from..e.until]
                        .iter()
                        .filter(|&&p| p > 0)
                        .count() as f32,
                ]
            })
            .collect();
        let common = [
            q.kind as f32,
            q.head as f32,
            q.length as f32,
            q.names.len() as f32,
            bit(q.neg),
            rank as f32,
            weight,
            high - weight,
            n as f32,
            matched.len() as f32,
            matched.len() as f32 / q.positions.len().max(1) as f32,
            pairs as f32,
            adjacent as f32,
            missing_names as f32,
            alias as f32,
            q.verbs.len() as f32,
            flags.iter().sum(),
            line.events.len() as f32,
        ];
        Self {
            line,
            positions,
            flags,
            before,
            after,
            common,
            event_features: events,
        }
    }

    fn token(&self, i: usize, q: &Question) -> [f32; TOKEN] {
        let s = self.line;
        let w = &s.words[i];
        let n = s.words.len();
        let lo = i.saturating_sub(4);
        let hi = (i + 5).min(n);
        let k = |j: usize| s.words.get(j).map_or(0., |t| t.kind as f32);
        let pos = |j: usize| self.positions.get(j).copied().unwrap_or(0) as f32;
        let prep = |j: usize| s.words.get(j).map_or(0., |t| t.prep as f32);
        let p = i.wrapping_sub(1);
        let mut row = [0.; TOKEN];
        row[..18].copy_from_slice(&self.common);
        row[18..23].copy_from_slice(&self.event_features[s.clause[i]]);
        row[23..].copy_from_slice(&[
            k(i),
            k(p),
            k(i + 1),
            k(i.wrapping_sub(2)),
            k(i + 2),
            prep(p),
            prep(i + 1),
            bit(prep(p) == q.prep as f32),
            pos(i),
            pos(p),
            pos(i + 1),
            self.flags[i],
            bit(q.aliases.contains(&w.root)),
            self.before[i] as f32,
            self.after[i] as f32,
            i as f32 / n as f32,
            (n - i - 1) as f32 / n as f32,
            w.frequency as f32,
            w.form.len() as f32,
            w.break_at as f32,
            s.words.get(i + 1).map_or(3., |t| t.break_at as f32),
            bit(w.name()),
            bit(w.number()),
            bit(w.form.ends_with('%')),
            self.positions[lo..i].iter().filter(|&&v| v > 0).count() as f32,
            self.positions[i + 1..hi].iter().filter(|&&v| v > 0).count() as f32,
            bit(i == 0),
            bit(i + 1 == n),
            bit(w.verb()),
            bit(w.content()),
            bit(w.negative()),
            bit(q.names.contains(&w.root)),
        ]);
        row
    }
}

#[pyclass(frozen)]
struct Engine {
    start: Forest,
    end: Forest,
    rank: Forest,
    gate: Forest,
    cutoff: f32,
}

fn bytes<'py>(py: Python<'py>, data: &[f32]) -> Bound<'py, PyBytes> {
    let output: Vec<u8> = data.iter().flat_map(|x| x.to_le_bytes()).collect();
    PyBytes::new(py, &output)
}

#[pymethods]
impl Engine {
    #[new]
    fn new(json: &str) -> PyResult<Self> {
        let data: serde_json::Value =
            serde_json::from_str(json).map_err(|_| PyValueError::new_err("Invalid profile"))?;
        Ok(Self {
            start: Forest::parse(&data["start"], TOKEN)?,
            end: Forest::parse(&data["end"], TOKEN)?,
            rank: Forest::parse(&data["rank"], PAIR)?,
            gate: Forest::parse(&data["gate"], GATE)?,
            cutoff: data["cutoff"].as_f64().unwrap_or(0.) as f32,
        })
    }

    fn token_rows<'py>(&self, py: Python<'py>, doc: &Passage, query: Query) -> Bound<'py, PyBytes> {
        let q = Question::from(query);
        let ranked = doc.select(&q);
        let mut data = Vec::new();
        for (r, (i, v)) in ranked.iter().enumerate() {
            let state = State::new(&doc.lines[*i], &q, r, *v, ranked[0].1);
            for j in 0..state.positions.len() {
                data.push((state.line.offset + j) as f32);
                data.extend(state.token(j, &q));
            }
        }
        bytes(py, &data)
    }

    fn interval_rows<'py>(
        &self,
        py: Python<'py>,
        doc: &Passage,
        query: Query,
        gate: bool,
    ) -> Bound<'py, PyBytes> {
        bytes(py, &interval::training(self, doc, query, gate))
    }

    fn infer(&self, py: Python<'_>, doc: &Passage, query: Query, inspect: bool) -> ResultRow {
        py.allow_threads(|| interval::infer(self, doc, query, inspect))
    }
}

#[pymodule]
fn _intervals(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<Passage>()?;
    m.add_class::<interval::competition::Competition>()?;
    m.add_class::<Engine>()
}
