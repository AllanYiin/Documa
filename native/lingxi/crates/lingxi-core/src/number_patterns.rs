//! Numeric dictionary patterns shared by the tokenizer and the dictionary editor.

use std::sync::LazyLock;

use regex::Regex;
use serde::{Deserialize, Serialize};

const SLOT: &str = "[@number]";
const MAX_NUMBER_BYTES: usize = 192;

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub enum NumberFormat {
    #[default]
    DotDecimal,
    CommaDecimal,
    IntegerOnly,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
pub enum NumberPatternPos {
    #[default]
    Neu,
    Nd,
    Nc,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct NumberPattern {
    pub pattern: String,
    #[serde(default)]
    pub pos: NumberPatternPos,
    #[serde(default = "enabled")]
    pub enabled: bool,
}

fn enabled() -> bool {
    true
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct SegmentationExclusion {
    pub word: String,
    #[serde(default)]
    pub pattern: Option<String>,
    #[serde(default)]
    pub protect_whole: bool,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub enum MeasurementCategory {
    // The first three variants keep their indexes in existing Postcard assets.
    Weight,
    Length,
    Volume,
    Currency,
    Science,
    Count,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct MeasurementUnit {
    pub unit: String,
    pub category: MeasurementCategory,
}

#[derive(Clone, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", default, deny_unknown_fields)]
pub struct NumberPatternSettings {
    pub number_format: NumberFormat,
    pub number_patterns: Vec<NumberPattern>,
    pub merge_exclusions: Vec<String>,
    pub segmentation_exclusions: Vec<SegmentationExclusion>,
    pub measurement_units: Vec<MeasurementUnit>,
}

impl NumberPatternSettings {
    pub fn validate(&self) -> Result<(), String> {
        let mut seen = std::collections::HashSet::new();
        for pattern in &self.number_patterns {
            let canonical = canonical_pattern(&pattern.pattern)?;
            if canonical != pattern.pattern || !seen.insert(canonical) {
                return Err(format!("樣板必須使用唯一的正式格式：{}", pattern.pattern));
            }
        }
        let mut exclusions = std::collections::HashSet::new();
        for exclusion in &self.segmentation_exclusions {
            if exclusion.word.trim().is_empty()
                || exclusion.word.contains(['\n', '\r'])
                || !exclusions.insert((&exclusion.word, &exclusion.pattern))
            {
                return Err("推論排除須為唯一的非空完整詞".into());
            }
            if let Some(pattern) = &exclusion.pattern {
                if canonical_pattern(pattern)? != *pattern {
                    return Err(format!("推論排除須使用正式樣板：{pattern}"));
                }
            }
        }
        if self
            .merge_exclusions
            .iter()
            .any(|word| word.trim().is_empty())
        {
            return Err("整併排除不可為空詞".into());
        }
        let mut units = std::collections::HashSet::new();
        for entry in &self.measurement_units {
            let name = entry.unit.as_str();
            if !valid_measurement_name(name) || !units.insert(name.to_ascii_lowercase()) {
                return Err(format!(
                    "單位名稱須唯一，並使用 1 至 24 個字元的單位名稱或符號：{name}"
                ));
            }
        }
        Ok(())
    }
}

fn valid_measurement_name(name: &str) -> bool {
    if name.is_empty() || name.chars().count() > 24 {
        return false;
    }
    let compact = name.chars().any(char::is_alphabetic)
        && name
            .chars()
            .all(|ch| ch.is_alphabetic() || matches!(ch, '²' | '³'));
    let english_abbreviation = name.split(' ').all(|part| {
        let letters = part.strip_suffix('.').unwrap_or(part);
        !letters.is_empty() && letters.bytes().all(|ch| ch.is_ascii_alphabetic())
    });
    let cubic_symbol = name.strip_suffix('3').is_some_and(|base| {
        let letters = base.strip_suffix('^').unwrap_or(base);
        !letters.is_empty() && letters.bytes().all(|ch| ch.is_ascii_alphabetic())
    });
    compact || english_abbreviation || cubic_symbol
}

pub fn canonical_pattern(input: &str) -> Result<String, String> {
    let input = input.trim();
    let canonical = if input.contains(SLOT) {
        input.to_owned()
    } else if input.contains("@number") {
        input.replace("@number", SLOT)
    } else {
        input.replace("@num", SLOT)
    };
    let Some((prefix, suffix)) = canonical.split_once(SLOT) else {
        return Err("請加入一個 @number 標籤，例如 @num個".into());
    };
    if (prefix.is_empty() && suffix.is_empty())
        || prefix.contains(['@', '[', ']'])
        || suffix.contains(['@', '[', ']'])
        || canonical.chars().any(char::is_control)
        || canonical.len() > 255
        || (prefix.trim().is_empty() && suffix.trim().is_empty())
    {
        return Err("樣板須有一個 @number 標籤和固定文字，且不得含換行".into());
    }
    Ok(canonical)
}

pub fn matches_whole(pattern: &str, word: &str, format: NumberFormat) -> Result<bool, String> {
    let pattern = canonical_pattern(pattern)?;
    Ok(matches_canonical(&pattern, word, format))
}

pub fn matching_word_indices(
    pattern: &str,
    words: &[String],
    format: NumberFormat,
) -> Result<Vec<u32>, String> {
    let pattern = canonical_pattern(pattern)?;
    Ok(words
        .iter()
        .enumerate()
        .filter_map(|(index, word)| {
            matches_canonical(&pattern, word, format).then_some(index as u32)
        })
        .collect())
}

fn matches_canonical(pattern: &str, word: &str, format: NumberFormat) -> bool {
    let (prefix, suffix) = pattern.split_once(SLOT).unwrap();
    word.strip_prefix(prefix)
        .and_then(|rest| rest.strip_suffix(suffix))
        .is_some_and(|number| accepts_number(prefix, suffix, number, format))
}

pub(crate) fn spans<'a>(
    pattern: &'a str,
    text: &'a str,
    format: NumberFormat,
    measurement: bool,
) -> impl Iterator<Item = (usize, usize)> + 'a {
    let (prefix, suffix) = if measurement {
        ("", pattern)
    } else {
        pattern.split_once(SLOT).unwrap()
    };
    text.char_indices().flat_map(move |(start, first)| {
        // Keep the ordinal prefix in inference. A whole-word maintenance
        // search still needs 第 explicitly to include ordinals in its results.
        let prefix = if !measurement && prefix.is_empty() && suffix == "名" && first == '第' {
            "第"
        } else {
            prefix
        };
        let rest = text[start..].strip_prefix(prefix).unwrap_or_default();
        let valid_start = rest.chars().next().is_some_and(number_start_char)
            && (!prefix.is_empty() || is_left_boundary(text, start));
        rest.char_indices()
            .map(|(byte, c)| byte + c.len_utf8())
            .take_while(move |&end| valid_start && end <= MAX_NUMBER_BYTES)
            .filter_map(move |end| {
                let following = if measurement {
                    strip_measurement_unit(&rest[end..], suffix)
                } else {
                    rest[end..].strip_prefix(suffix)
                }?;
                if (suffix.is_empty() && !is_left_boundary_of_number_end(following))
                    || (measurement
                        && suffix
                            .trim_end_matches('.')
                            .chars()
                            .next_back()
                            .is_some_and(|ch| {
                                ch.is_ascii_alphanumeric() || matches!(ch, '²' | '³')
                            })
                        && following.starts_with(|ch: char| {
                            ch.is_ascii_alphanumeric() || matches!(ch, '_' | '^' | '²' | '³')
                        }))
                    || !accepts_number(prefix, suffix, &rest[..end], format)
                {
                    return None;
                }
                Some((start, text.len() - following.len()))
            })
    })
}

fn strip_measurement_unit<'a>(text: &'a str, unit: &str) -> Option<&'a str> {
    let mut parts = unit.split(' ');
    let mut rest = text
        .trim_start_matches(is_measurement_space)
        .strip_prefix(parts.next()?)?;
    for part in parts {
        let after_space = rest.trim_start_matches(is_measurement_space);
        if rest.len() == after_space.len() {
            return None;
        }
        rest = after_space.strip_prefix(part)?;
    }
    Some(rest)
}

fn is_measurement_space(ch: char) -> bool {
    is_horizontal_space(ch) || ch == '\u{202f}'
}

pub(crate) fn unit_matches_exclusion(unit: &str, pattern: &str) -> bool {
    pattern
        .strip_prefix(SLOT)
        .is_some_and(|suffix| suffix.trim_start() == unit)
}

fn number_start_char(c: char) -> bool {
    let c = narrow(c);
    c.is_ascii_alphanumeric()
        || matches!(c, '+' | '-' | '.' | ',' | '負' | '负' | '正')
        || chinese_digit(c).is_some()
        || chinese_unit(c).is_some()
}

fn is_left_boundary(text: &str, start: usize) -> bool {
    if text[start..].starts_with(is_sign) && !is_unary_sign(text, start) {
        return false;
    }
    let mut preceding = text[..start].char_indices().rev();
    let Some((previous_start, previous)) = preceding.next() else {
        return true;
    };
    let previous = narrow(previous);
    if previous.is_ascii_alphanumeric()
        || matches!(previous, '_' | '第')
        || chinese_digit(previous).is_some()
        || chinese_unit(previous).is_some()
    {
        return false;
    }
    if matches!(previous, '點' | '点') && text[start..].starts_with(|c| chinese_digit(c).is_some())
    {
        return preceding
            .next()
            .is_none_or(|(_, c)| chinese_digit(c).is_none());
    }
    if matches!(previous, '+' | '-') {
        return !is_unary_sign(text, previous_start) && !is_exponent_sign(&text[..previous_start]);
    }
    if matches!(previous, '.' | ',' | '^' | '×') {
        return !preceding
            .next()
            .is_some_and(|(_, c)| matches!(narrow(c), '0'..='9' | 'e' | 'E'));
    }
    if previous.is_whitespace()
        && text[..start]
            .trim_end_matches(is_horizontal_space)
            .rsplit_once(is_horizontal_space)
            .is_some_and(|(left, last)| {
                last.eq_ignore_ascii_case("point")
                    && left
                        .trim_end_matches(is_horizontal_space)
                        .rsplit(is_horizontal_space)
                        .next()
                        .is_some_and(english_number)
            })
    {
        return false;
    }
    true
}

fn is_sign(c: char) -> bool {
    matches!(narrow(c), '+' | '-')
}

fn is_horizontal_space(c: char) -> bool {
    matches!(c, ' ' | '\t' | '\u{00a0}' | '\u{3000}')
}

fn is_exponent_sign(left: &str) -> bool {
    left.ends_with('^')
        || left.strip_suffix(['e', 'E']).is_some_and(|prefix| {
            prefix
                .chars()
                .next_back()
                .is_some_and(|c| narrow(c).is_ascii_digit())
        })
}

fn is_unary_sign(text: &str, start: usize) -> bool {
    let before = &text[..start];
    if is_exponent_sign(before) {
        return false;
    }
    let left = before.trim_end_matches(is_horizontal_space);
    let Some(last) = left.chars().next_back() else {
        return true;
    };
    let c = narrow(last);
    let number_ending = |ch: char| {
        narrow(ch).is_ascii_digit() || chinese_digit(ch).is_some() || chinese_unit(ch).is_some()
    };
    if number_ending(last) || matches!(c, ')' | ']' | '}' | '_' | '⁰'..='⁹') {
        return false;
    }
    if matches!(
        last,
        '個' | '个' | '名' | '位' | '人' | '件' | '隻' | '只' | '本' | '枚' | '元' | '%' | '％'
    ) {
        return !left[..left.len() - last.len_utf8()].ends_with(number_ending);
    }
    if c.is_ascii_alphabetic() {
        let previous_word = left
            .rsplit(|ch: char| !narrow(ch).is_ascii_alphanumeric())
            .next()
            .unwrap_or_default();
        return left.len() != before.len() && previous_word.chars().count() != 1;
    }
    true
}

/// Extend an unsigned number's span over an immediately adjacent unary sign.
pub(crate) fn with_adjacent_sign(text: &str, start: usize) -> usize {
    text[..start]
        .char_indices()
        .next_back()
        .filter(|&(index, c)| is_sign(c) && is_unary_sign(text, index))
        .map_or(start, |(index, _)| index)
}

fn is_left_boundary_of_number_end(following: &str) -> bool {
    !following.chars().next().map(narrow).is_some_and(|c| {
        c.is_ascii_alphanumeric()
            || c == '_'
            || chinese_digit(c).is_some()
            || chinese_unit(c).is_some()
    })
}

static DOT_DECIMAL: LazyLock<Regex> = LazyLock::new(|| numeric_regex('.', ','));
static COMMA_DECIMAL: LazyLock<Regex> = LazyLock::new(|| numeric_regex(',', '.'));
static INTEGER: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
    r"^[+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:[eE]\+?[0-9]+|[ ]*[×xX][ ]*10(?:[ ]*\^[ ]*\+?[0-9]+|⁺?[⁰¹²³⁴⁵⁶⁷⁸⁹]+))?[十百千萬万億亿兆]?$"
).unwrap()
});

fn numeric_regex(decimal: char, group: char) -> Regex {
    let decimal = regex::escape(&decimal.to_string());
    let group = regex::escape(&group.to_string());
    Regex::new(&format!(
        r"^[+-]?(?:(?:[0-9]+|[0-9]{{1,3}}(?:{group}[0-9]{{3}})+)(?:{decimal}[0-9]+)?|{decimal}[0-9]+)(?:[eE][+-]?[0-9]+|[ ]*[×xX][ ]*10(?:[ ]*\^[ ]*[+-]?[0-9]+|[⁺⁻]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+))?[十百千萬万億亿兆]?$"
    ))
    .unwrap()
}

fn narrow(c: char) -> char {
    match c {
        '！'..='～' => char::from_u32(c as u32 - 0xfee0).unwrap(),
        '−' => '-',
        _ => c,
    }
}

fn accepts_number(prefix: &str, suffix: &str, number: &str, format: NumberFormat) -> bool {
    let ordinal = prefix.ends_with('第');
    if number.is_empty() || number.len() > MAX_NUMBER_BYTES {
        return false;
    }
    if ordinal && number.starts_with(|c| matches!(narrow(c), '+' | '-' | '負' | '负' | '正')) {
        return false;
    }
    let narrowed;
    let number = if number.is_ascii() {
        number
    } else {
        narrowed = number.chars().map(narrow).collect::<String>();
        &narrowed
    };
    if ordinal || suffix == "名" || format == NumberFormat::IntegerOnly {
        if number.contains(['.', '點', '点'])
            || number
                .split(' ')
                .any(|word| word.eq_ignore_ascii_case("point"))
            || (ordinal
                && number.split(' ').next().is_some_and(|word| {
                    ["minus", "negative", "plus", "positive"]
                        .iter()
                        .any(|sign| word.eq_ignore_ascii_case(sign))
                }))
        {
            return false;
        }
        INTEGER.is_match(number) || chinese_number(number) || english_number(number)
    } else {
        let regex = match format {
            NumberFormat::DotDecimal | NumberFormat::IntegerOnly => &*DOT_DECIMAL,
            NumberFormat::CommaDecimal => &*COMMA_DECIMAL,
        };
        regex.is_match(number) || chinese_number(number) || english_number(number)
    }
}

fn chinese_digit(c: char) -> Option<u8> {
    Some(match c {
        '零' | '〇' | '○' => 0,
        '一' | '壹' => 1,
        '二' | '兩' | '两' | '貳' | '贰' | '弍' => 2,
        '三' | '參' | '叁' | '叄' => 3,
        '四' | '肆' => 4,
        '五' | '伍' => 5,
        '六' | '陸' | '陆' => 6,
        '七' | '柒' => 7,
        '八' | '捌' => 8,
        '九' | '玖' => 9,
        _ => return None,
    })
}

fn chinese_unit(c: char) -> Option<u8> {
    Some(match c {
        '十' | '拾' => 1,
        '百' | '佰' => 2,
        '千' | '仟' => 3,
        '萬' | '万' => 4,
        '億' | '亿' => 8,
        '兆' => 12,
        _ => return None,
    })
}

fn chinese_number(text: &str) -> bool {
    let text = text
        .strip_prefix(['負', '负', '正', '+', '-'])
        .unwrap_or(text);
    let (integer, fraction) = text
        .split_once(['點', '点'])
        .map_or((text, None), |(a, b)| (a, Some(b)));
    if fraction.is_some_and(|s| s.is_empty() || !s.chars().all(|c| chinese_digit(c).is_some())) {
        return false;
    }
    if integer.is_empty() {
        return false;
    }
    if integer.chars().all(|c| chinese_digit(c).is_some()) {
        return true;
    }

    let mut large = u8::MAX;
    let mut small = 4;
    let mut digit = None;
    let mut seen_unit = false;
    for c in integer.chars() {
        if let Some(value) = chinese_digit(c) {
            if digit.is_some_and(|previous| previous != 0) || (value == 0 && digit.is_some()) {
                return false;
            }
            digit = Some(value);
        } else if let Some(unit) = chinese_unit(c) {
            if unit < 4 {
                if unit >= small || digit == Some(0) || (digit.is_none() && seen_unit) {
                    return false;
                }
                small = unit;
            } else {
                if unit >= large || digit == Some(0) {
                    return false;
                }
                large = unit;
                small = 4;
            }
            seen_unit = true;
            digit = None;
        } else {
            return false;
        }
    }
    seen_unit && digit != Some(0)
}

fn english_number(text: &str) -> bool {
    if !text.as_bytes().first().is_some_and(u8::is_ascii_alphabetic) || text.ends_with(' ') {
        return false;
    }
    let lower = text.to_ascii_lowercase();
    let text = lower
        .strip_prefix("minus ")
        .or_else(|| lower.strip_prefix("negative "))
        .or_else(|| lower.strip_prefix("plus "))
        .or_else(|| lower.strip_prefix("positive "))
        .unwrap_or(&lower);
    let expanded = text.replace('-', " ");
    let words: Vec<_> = expanded.split(' ').collect();
    if words.iter().any(|word| word.is_empty()) {
        return false;
    }
    for (left, right) in text.match_indices('-') {
        let left_word = text[..left].rsplit(' ').next().unwrap();
        let right_word = text[left + right.len()..].split(' ').next().unwrap();
        if !tens(left_word) || !ones(right_word) {
            return false;
        }
    }
    let decimal = words.iter().position(|&word| word == "point");
    let (integer, fraction) =
        decimal.map_or((&words[..], &[][..]), |i| (&words[..i], &words[i + 1..]));
    if decimal.is_some()
        && (fraction.is_empty() || !fraction.iter().all(|word| *word == "zero" || ones(word)))
    {
        return false;
    }
    if integer == ["zero"] {
        return true;
    }
    let mut remaining = integer;
    let mut previous_scale = usize::MAX;
    let scales = [
        "thousand",
        "million",
        "billion",
        "trillion",
        "quadrillion",
        "quintillion",
    ];
    while let Some((index, scale)) = remaining.iter().enumerate().find_map(|(index, word)| {
        scales
            .iter()
            .position(|scale| scale == word)
            .map(|scale| (index, scale))
    }) {
        if scale >= previous_scale || !english_group(&remaining[..index]) {
            return false;
        }
        previous_scale = scale;
        remaining = &remaining[index + 1..];
    }
    if previous_scale == usize::MAX {
        english_group(remaining)
    } else {
        remaining.is_empty() || english_group(remaining.strip_prefix(&["and"]).unwrap_or(remaining))
    }
}

fn ones(word: &str) -> bool {
    matches!(
        word,
        "one" | "two" | "three" | "four" | "five" | "six" | "seven" | "eight" | "nine"
    )
}

fn tens(word: &str) -> bool {
    matches!(
        word,
        "twenty" | "thirty" | "forty" | "fifty" | "sixty" | "seventy" | "eighty" | "ninety"
    )
}

fn english_group(words: &[&str]) -> bool {
    let tail = match words {
        [head, "hundred", tail @ ..] if ones(head) => {
            if tail.is_empty() {
                return true;
            }
            tail.strip_prefix(&["and"]).unwrap_or(tail)
        }
        _ => words,
    };
    match tail {
        [word] => {
            ones(word)
                || tens(word)
                || matches!(
                    *word,
                    "ten"
                        | "eleven"
                        | "twelve"
                        | "thirteen"
                        | "fourteen"
                        | "fifteen"
                        | "sixteen"
                        | "seventeen"
                        | "eighteen"
                        | "nineteen"
                )
        }
        [a, b] => tens(a) && ones(b),
        _ => false,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn integer_format_rejects_fractions_without_rejecting_thousands_commas() {
        for word in ["1,234個", "−1,234個", "壹佰個", "one hundred個"] {
            assert!(
                matches_whole("@num個", word, NumberFormat::IntegerOnly).unwrap(),
                "{word}"
            );
        }
        for word in ["1.5個", "1,5個", "三點五個", "one point five個", "1.2e3個"] {
            assert!(
                !matches_whole("@num個", word, NumberFormat::IntegerOnly).unwrap(),
                "{word}"
            );
        }
        assert!(matches_whole("@num個", "1.5個", NumberFormat::DotDecimal).unwrap());
    }

    #[test]
    fn count_and_rank_queries_keep_grouped_integers_and_distinct_words() {
        for format in [NumberFormat::DotDecimal, NumberFormat::CommaDecimal] {
            for word in ["1,234名", "１，２３４名", "−1,234名", "壹佰名", "1e3名"] {
                assert!(matches_whole("@num名", word, format).unwrap(), "{word}");
            }
            for word in [
                "第一名",
                "第1,234名",
                "1.5名",
                "1,5名",
                "1.000名",
                "三點五名",
                "one point five名",
                "1e-3名",
            ] {
                assert!(!matches_whole("@num名", word, format).unwrap(), "{word}");
            }
            assert!(matches_whole("第@num名", "第1,234名", format).unwrap());
            assert!(!matches_whole("第@num名", "第−3名", format).unwrap());
            assert!(!matches_whole("第@num名", "第1.5名", format).unwrap());
        }
    }

    #[test]
    fn whole_word_matches_the_shared_golden_cases() {
        let cases: serde_json::Value =
            serde_json::from_str(include_str!("../../../tests/golden/number-patterns.json"))
                .unwrap();
        for (key, expected) in [("matches", true), ("nonMatches", false)] {
            for item in cases[key].as_array().unwrap() {
                let word = item.as_str().unwrap();
                assert_eq!(
                    matches_whole("@num個", word, NumberFormat::DotDecimal).unwrap(),
                    expected,
                    "{word}"
                );
            }
        }
        assert!(matches_whole("@num個", "1.234,5個", NumberFormat::CommaDecimal).unwrap());
        assert!(!matches_whole("@num個", "1.234,5個", NumberFormat::DotDecimal).unwrap());
    }
}
