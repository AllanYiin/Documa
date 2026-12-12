//! Opt-in diagnostics emitted by the same resolver as ordinary tokenization.

use std::borrow::Cow;

use serde::Serialize;

use crate::number_patterns::NumberPatternPos;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub enum NumberRuleKind {
    Pattern,
    Measurement,
    Builtin,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub enum NumberDecision {
    Selected,
    Blocked,
    Shadowed,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub enum NumberReason {
    Selected,
    ProtectedSpan,
    InferenceExclusion,
    LowerPriority,
    PosConflict,
    Overlap,
    Recut,
}

/// A configured rule considered for a particular original UTF-8 span.
#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct NumberCandidate {
    pub rule_id: String,
    pub rule_kind: NumberRuleKind,
    pub scope: String,
    pub definition: String,
    pub pos: NumberPatternPos,
    pub byte_start: usize,
    pub byte_end: usize,
    pub decision: NumberDecision,
    pub reason_code: NumberReason,
}

impl NumberCandidate {
    pub(super) fn new(
        scope: &str,
        definition: &str,
        rule_kind: NumberRuleKind,
        pos: NumberPatternPos,
        span: (usize, usize),
        blocked_reason: Option<NumberReason>,
    ) -> Self {
        let kind = match rule_kind {
            NumberRuleKind::Pattern => "pattern",
            NumberRuleKind::Measurement => "measurement",
            NumberRuleKind::Builtin => "builtin",
        };
        let identity = format!("{}:{scope}:{kind}:{definition}", scope.len());
        let rule_id = format!(
            "number:{:032x}",
            xxhash_rust::xxh3::xxh3_128(identity.as_bytes())
        );
        Self {
            rule_id,
            rule_kind,
            scope: scope.to_owned(),
            definition: definition.to_owned(),
            pos,
            byte_start: span.0,
            byte_end: span.1,
            decision: if blocked_reason.is_some() {
                NumberDecision::Blocked
            } else {
                NumberDecision::Shadowed
            },
            reason_code: blocked_reason.unwrap_or(NumberReason::Overlap),
        }
    }
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct NumberToken<'a> {
    #[serde(rename = "w")]
    pub word: &'a str,
    #[serde(rename = "t")]
    pub tag: &'a str,
    #[serde(rename = "s")]
    pub byte_start: usize,
    #[serde(rename = "e")]
    pub byte_end: usize,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub number_rule: Option<&'static str>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub rule_id: Option<Cow<'static, str>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub rule_kind: Option<NumberRuleKind>,
}

/// Tokens and configured candidates for the same segmentation, in UTF-8 byte coordinates.
#[derive(Debug, Serialize)]
pub struct NumberAnalysis<'a> {
    pub tokens: Vec<NumberToken<'a>>,
    pub candidates: Vec<NumberCandidate>,
}
