use crate::number_patterns::{self, MeasurementCategory, NumberFormat, NumberPatternPos};
use crate::rules::{self, RuleAction, RuleBucket, RuleTrace};
use crate::{
    NumberCandidate, NumberDecision, NumberReason, NumberRuleKind, PipelineScratch, SegKind,
    Segment, Segmenter,
};

const EXCLUSION_RULE: &str = "post.number_pattern_exclusion";
const WORD_RULE: &str = "post.number_pattern_literal";

struct Alternative {
    segment: Segment,
    score: i64,
    rule: &'static str,
    diagnostic_index: Option<usize>,
}

fn overlaps(start: usize, end: usize, other_start: usize, other_end: usize) -> bool {
    start < other_end && other_start < end
}

impl Segmenter {
    pub(super) fn resolve_number_patterns(
        &self,
        text: &str,
        segments: &mut Vec<Segment>,
        trace: &mut Vec<RuleTrace>,
        mut diagnostics: Option<&mut Vec<NumberCandidate>>,
    ) {
        let mut alternatives = Vec::new();
        let exclusions: Vec<_> = self
            .number_patterns
            .iter()
            .flat_map(|installed| &installed.settings.segmentation_exclusions)
            .flat_map(|exclusion| {
                text.match_indices(&exclusion.word)
                    .map(move |(start, word)| (start, start + word.len(), exclusion))
            })
            .collect();
        let mut excluded = Vec::new();
        for (order, installed) in self.number_patterns.iter().enumerate() {
            let settings = &installed.settings;
            let manual = settings
                .number_patterns
                .iter()
                .filter(|pattern| pattern.enabled)
                .map(|pattern| {
                    (
                        pattern.pattern.as_str(),
                        pattern.pos,
                        settings.number_format,
                        false,
                    )
                });
            // Physical quantities can be fractional even in a dictionary whose
            // manually authored count patterns are set to integer-only.
            let unit_format = match settings.number_format {
                NumberFormat::IntegerOnly => NumberFormat::DotDecimal,
                format => format,
            };
            let units = settings
                .measurement_units
                .iter()
                .filter(|entry| {
                    let first = entry
                        .unit
                        .split_once(' ')
                        .map_or(entry.unit.as_str(), |(first, _)| first);
                    text.contains(first)
                })
                .map(|entry| {
                    (
                        entry.unit.as_str(),
                        NumberPatternPos::Neu,
                        if entry.category == MeasurementCategory::Count {
                            settings.number_format
                        } else {
                            unit_format
                        },
                        true,
                    )
                });
            for (pattern, pos, format, measurement) in manual.chain(units) {
                let (rule, rule_kind) = if measurement {
                    (rules::POST_MEASUREMENT_UNIT, NumberRuleKind::Measurement)
                } else {
                    (rules::POST_NUMBER_PATTERN, NumberRuleKind::Pattern)
                };
                for (start, end) in number_patterns::spans(pattern, text, format, measurement) {
                    let protected_span = protected(segments, trace, start, end, text);
                    let excluded_span = !protected_span
                        && exclusions.iter().any(|(left, right, exclusion)| {
                            overlaps(start, end, *left, *right)
                                && exclusion.pattern.as_deref().is_none_or(|excluded| {
                                    if measurement {
                                        number_patterns::unit_matches_exclusion(pattern, excluded)
                                    } else {
                                        excluded == pattern
                                    }
                                })
                        });
                    let diagnostic_index = diagnostics.as_deref_mut().map(|items| {
                        let reason = if protected_span {
                            Some(NumberReason::ProtectedSpan)
                        } else if excluded_span {
                            Some(NumberReason::InferenceExclusion)
                        } else {
                            None
                        };
                        let index = items.len();
                        items.push(NumberCandidate::new(
                            &installed.scope,
                            pattern,
                            rule_kind,
                            pos,
                            (start, end),
                            reason,
                        ));
                        index
                    });
                    if protected_span {
                        continue;
                    }
                    if excluded_span {
                        excluded.push(RuleTrace {
                            rule_id: EXCLUSION_RULE,
                            bucket: RuleBucket::Post,
                            action: RuleAction::Protect,
                            byte_start: start,
                            byte_end: end,
                        });
                        continue;
                    }
                    let kind = match pos {
                        NumberPatternPos::Neu => SegKind::Num,
                        NumberPatternPos::Nd => SegKind::Time,
                        NumberPatternPos::Nc => SegKind::Location,
                    };
                    let width = text[start..end].chars().count() as i64;
                    alternatives.push(Alternative {
                        segment: Segment {
                            byte_start: start,
                            byte_end: end,
                            kind,
                        },
                        score: width * 256 + order.min(255) as i64,
                        rule,
                        diagnostic_index,
                    });
                }
            }
        }
        if alternatives.is_empty() && exclusions.is_empty() {
            return;
        }

        let mut literals = Vec::new();
        for found in self.dict.matches(text) {
            let start = found.byte_start;
            let end = found.byte_end;
            let explicit = exclusions.iter().any(|(left, right, exclusion)| {
                exclusion.protect_whole && start == *left && end == *right
            });
            let longer = alternatives.iter().any(|candidate| {
                start <= candidate.segment.byte_start
                    && candidate.segment.byte_end <= end
                    && (start < candidate.segment.byte_start || candidate.segment.byte_end < end)
            });
            if (explicit || longer) && !protected(segments, trace, start, end, text) {
                let width = text[start..end].chars().count() as i64;
                literals.push(Alternative {
                    segment: Segment {
                        byte_start: start,
                        byte_end: end,
                        kind: SegKind::Dict(found.word_id),
                    },
                    score: if explicit {
                        1_000_000_000 + width * 256
                    } else {
                        width * 256
                    },
                    rule: if explicit { EXCLUSION_RULE } else { WORD_RULE },
                    diagnostic_index: None,
                });
            }
        }
        alternatives.extend(literals);
        let chosen = best_route(alternatives);
        if chosen.is_empty() {
            self.recut_exclusions(text, segments, trace, &exclusions, &excluded);
            trace.extend(excluded);
            return;
        }
        trace.retain(|item| {
            !chosen.iter().any(|edge| {
                overlaps(
                    item.byte_start,
                    item.byte_end,
                    edge.segment.byte_start,
                    edge.segment.byte_end,
                )
            })
        });
        let base = std::mem::take(segments);
        let mut cursor = 0;
        let mut base_index = 0;
        let mut scratch = PipelineScratch {
            chunks: Vec::new(),
            segments: Vec::new(),
        };
        for edge in &chosen {
            self.copy_number_gap(
                text,
                &base,
                &mut base_index,
                cursor..edge.segment.byte_start,
                &mut scratch,
                segments,
                trace,
            );
            cursor = edge.segment.byte_end;
            segments.push(edge.segment);
            trace.push(RuleTrace {
                rule_id: edge.rule,
                bucket: RuleBucket::Post,
                action: RuleAction::Merge,
                byte_start: edge.segment.byte_start,
                byte_end: cursor,
            });
        }
        self.copy_number_gap(
            text,
            &base,
            &mut base_index,
            cursor..text.len(),
            &mut scratch,
            segments,
            trace,
        );
        self.recut_exclusions(text, segments, trace, &exclusions, &excluded);
        if let Some(items) = diagnostics {
            record_outcome(items, &chosen, segments);
        }
        trace.extend(excluded);
        trace.sort_by_key(|item| item.byte_start);
    }

    /// Remove generic numeric pre-cuts inside an excluded expression. Keep the
    /// normal dictionary decoder available even when the expression is unlisted.
    fn recut_exclusions(
        &self,
        text: &str,
        segments: &mut Vec<Segment>,
        trace: &mut Vec<RuleTrace>,
        exclusions: &[(usize, usize, &number_patterns::SegmentationExclusion)],
        excluded: &[RuleTrace],
    ) {
        for &(start, end, _) in exclusions {
            if !excluded
                .iter()
                .any(|item| overlaps(start, end, item.byte_start, item.byte_end))
                || !text[start..end].chars().all(crate::chunk::is_han_char)
                || !trace.iter().any(|item| {
                    matches!(
                        item.rule_id,
                        rules::PRE_CHINESE_TIME | rules::PRE_CHINESE_QUANTITY
                    ) && start <= item.byte_start
                        && item.byte_end <= end
                })
            {
                continue;
            }
            let from = segments.partition_point(|segment| segment.byte_end <= start);
            let to = segments.partition_point(|segment| segment.byte_start < end);
            if from == to || segments[from].byte_start != start || segments[to - 1].byte_end != end
            {
                continue;
            }
            let mut ordinary = Vec::new();
            crate::dag::cut_viterbi(
                &self.dict,
                &self.bmes,
                &text[start..end],
                start,
                &mut ordinary,
            );
            segments.splice(from..to, ordinary);
            trace.retain(|item| {
                !matches!(
                    item.rule_id,
                    rules::PRE_CHINESE_TIME | rules::PRE_CHINESE_QUANTITY
                ) || item.byte_start < start
                    || end < item.byte_end
            });
        }
    }

    #[allow(clippy::too_many_arguments)]
    fn copy_number_gap(
        &self,
        text: &str,
        base: &[Segment],
        index: &mut usize,
        gap: std::ops::Range<usize>,
        scratch: &mut PipelineScratch,
        out: &mut Vec<Segment>,
        trace: &mut Vec<RuleTrace>,
    ) {
        while let Some(&segment) = base.get(*index) {
            if segment.byte_start >= gap.end {
                break;
            }
            if segment.byte_end > gap.start {
                let start = segment.byte_start.max(gap.start);
                let end = segment.byte_end.min(gap.end);
                if start == segment.byte_start && end == segment.byte_end {
                    out.push(segment);
                } else if start < end {
                    self.cut_range(text, start, end, scratch, out, trace);
                }
            }
            if segment.byte_end > gap.end {
                break;
            }
            *index += 1;
        }
    }
}

fn protected(
    segments: &[Segment],
    trace: &[RuleTrace],
    start: usize,
    end: usize,
    text: &str,
) -> bool {
    let first = segments.partition_point(|segment| segment.byte_end <= start);
    segments[first..]
        .iter()
        .take_while(|segment| segment.byte_start < end)
        .any(|segment| {
            matches!(segment.kind, SegKind::Url | SegKind::Email)
                || (segment.kind == SegKind::Time
                    && segment.byte_start <= start
                    && end <= segment.byte_end
                    && (segment.byte_start < start || end < segment.byte_end))
        })
        || trace.iter().any(|item| {
            overlaps(start, end, item.byte_start, item.byte_end)
                && match item.rule_id {
                    rules::PRE_MIXED_DICT_ANCHOR => item.byte_start < start || end < item.byte_end,
                    rules::PRE_MODEL_IDENTIFIER => {
                        !text[..item.byte_start].ends_with(|c: char| c.is_ascii_digit())
                    }
                    _ => false,
                }
        })
}

fn record_outcome(items: &mut [NumberCandidate], chosen: &[Alternative], segments: &[Segment]) {
    for edge in chosen {
        let Some(index) = edge.diagnostic_index else {
            continue;
        };
        let item = &mut items[index];
        let survived = segments
            .binary_search_by_key(&edge.segment.byte_start, |segment| segment.byte_start)
            .is_ok_and(|i| segments[i] == edge.segment);
        (item.decision, item.reason_code) = if survived {
            (NumberDecision::Selected, NumberReason::Selected)
        } else {
            (NumberDecision::Blocked, NumberReason::Recut)
        };
    }
    for index in 0..items.len() {
        let item = &items[index];
        if item.decision != NumberDecision::Shadowed {
            continue;
        }
        let first = chosen.partition_point(|edge| edge.segment.byte_end <= item.byte_start);
        let Some(winner) = chosen.get(first).filter(|edge| {
            edge.segment.byte_start == item.byte_start && edge.segment.byte_end == item.byte_end
        }) else {
            continue;
        };
        items[index].reason_code = if winner
            .diagnostic_index
            .is_some_and(|i| items[i].pos != item.pos)
        {
            NumberReason::PosConflict
        } else {
            NumberReason::LowerPriority
        };
    }
}

/// Weighted interval decoding over baseline edges (zero gain) and competing
/// numeric/literal edges. Untouched baseline edges retain their existing scores.
fn best_route(mut candidates: Vec<Alternative>) -> Vec<Alternative> {
    candidates.sort_by_key(|edge| (edge.segment.byte_end, edge.segment.byte_start, edge.score));
    let mut best: Vec<(i64, Option<(usize, usize)>)> = vec![(0, None)];
    for (i, edge) in candidates.iter().enumerate() {
        let compatible = candidates[..i]
            .partition_point(|previous| previous.segment.byte_end <= edge.segment.byte_start);
        let score = best[compatible].0 + edge.score;
        best.push(if score > best[i].0 {
            (score, Some((i, compatible)))
        } else {
            best[i]
        });
    }
    let mut chosen = Vec::new();
    let mut cursor = candidates.len();
    while let Some((index, previous)) = best[cursor].1 {
        chosen.push(index);
        cursor = previous;
    }
    chosen.reverse();
    let mut chosen = chosen.into_iter().peekable();
    candidates
        .into_iter()
        .enumerate()
        .filter_map(|(i, edge)| (chosen.next_if_eq(&i).is_some()).then_some(edge))
        .collect()
}
