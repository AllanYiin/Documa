use unicode_normalization::UnicodeNormalization;

use crate::text_model::{PositionedGlyph, SeparatorOrigin, TextSeparator, WritingMode};

#[derive(Debug, Default)]
pub(crate) struct AutoLayoutResult {
    pub text: String,
    pub separators: Vec<TextSeparator>,
    pub inserted_spaces: usize,
    pub inserted_line_breaks: usize,
    pub ambiguous_boundaries: usize,
    pub reading_order_ambiguous: bool,
}

#[derive(Debug)]
struct Line<'a> {
    glyphs: Vec<&'a PositionedGlyph>,
    normal_center: f64,
    max_font_size: f64,
}

pub(crate) fn auto_layout(page_index: usize, glyphs: &[PositionedGlyph]) -> AutoLayoutResult {
    if glyphs.is_empty() {
        return AutoLayoutResult::default();
    }

    let mut groups: Vec<OrientationGroup<'_>> = Vec::new();
    for glyph in glyphs {
        if let Some(group) = groups.iter_mut().find(|group| {
            group.rotation_bucket == glyph.rotation_bucket
                && group.writing_mode == glyph.writing_mode
        }) {
            group.glyphs.push(glyph);
        } else {
            groups.push(OrientationGroup {
                rotation_bucket: glyph.rotation_bucket,
                writing_mode: glyph.writing_mode,
                glyphs: vec![glyph],
            });
        }
    }
    groups.sort_by_key(|group| {
        group
            .glyphs
            .first()
            .map_or(u64::MAX, |glyph| glyph.source_ordinal)
    });

    let mixed_orientation = groups.len() > 1;
    // Do not move rotated figure labels to the end of a multi-column page.
    if mixed_orientation
        && groups
            .iter()
            .all(|group| group.writing_mode == WritingMode::Horizontal)
    {
        return source_with_separators(page_index, &glyphs.iter().collect::<Vec<_>>());
    }
    let mut result = AutoLayoutResult {
        reading_order_ambiguous: mixed_orientation,
        ambiguous_boundaries: usize::from(mixed_orientation),
        ..AutoLayoutResult::default()
    };
    let mut previous_source_ordinal = None;
    for group in groups {
        let before_source_ordinal = group.glyphs.first().map(|glyph| glyph.source_ordinal);
        let group_last_source_ordinal = group.glyphs.iter().map(|glyph| glyph.source_ordinal).max();
        let group_result = layout_orientation(page_index, &group.glyphs, group.writing_mode);
        if !result.text.is_empty() && !group_result.text.is_empty() {
            result.text.push('\n');
            result.inserted_line_breaks = result.inserted_line_breaks.saturating_add(1);
            result.separators.push(TextSeparator {
                page_index,
                after_source_ordinal: previous_source_ordinal,
                before_source_ordinal,
                text: "\n".to_owned(),
                origin: SeparatorOrigin::GeometryLineBreak,
            });
        }
        result.text.push_str(&group_result.text);
        result.separators.extend(group_result.separators);
        result.inserted_spaces = result
            .inserted_spaces
            .saturating_add(group_result.inserted_spaces);
        result.inserted_line_breaks = result
            .inserted_line_breaks
            .saturating_add(group_result.inserted_line_breaks);
        result.ambiguous_boundaries = result
            .ambiguous_boundaries
            .saturating_add(group_result.ambiguous_boundaries);
        result.reading_order_ambiguous |= group_result.reading_order_ambiguous;
        previous_source_ordinal = group_last_source_ordinal.or(previous_source_ordinal);
    }
    result
}

#[derive(Debug)]
struct OrientationGroup<'a> {
    rotation_bucket: i16,
    writing_mode: WritingMode,
    glyphs: Vec<&'a PositionedGlyph>,
}

fn layout_orientation(
    page_index: usize,
    glyphs: &[&PositionedGlyph],
    writing_mode: WritingMode,
) -> AutoLayoutResult {
    if writing_mode == WritingMode::Vertical {
        return content_order_fallback(glyphs, true);
    }

    let baseline = glyphs[0].baseline;
    let mut ordered = glyphs.to_vec();
    ordered.sort_by(|left, right| {
        normal_projection(right, baseline)
            .total_cmp(&normal_projection(left, baseline))
            .then_with(|| {
                along_projection(left, baseline).total_cmp(&along_projection(right, baseline))
            })
            .then_with(|| left.source_ordinal.cmp(&right.source_ordinal))
    });
    let lines = cluster_lines(ordered, baseline);
    if has_multi_column_or_severe_overlap(&lines, baseline) {
        if lines.len() > 1 {
            return source_with_separators(page_index, glyphs);
        }
        return content_order_fallback(glyphs, true);
    }

    let mut result = AutoLayoutResult::default();
    for (line_index, mut line) in lines.into_iter().enumerate() {
        line.glyphs.sort_by(|left, right| {
            along_projection(left, baseline)
                .total_cmp(&along_projection(right, baseline))
                .then_with(|| left.source_ordinal.cmp(&right.source_ordinal))
        });
        if line_index > 0 && !result.text.ends_with('\n') {
            let before = line.glyphs.first().map(|glyph| glyph.source_ordinal);
            let after = glyphs
                .iter()
                .filter(|glyph| before.is_none_or(|before| glyph.source_ordinal < before))
                .map(|glyph| glyph.source_ordinal)
                .max();
            result.text.push('\n');
            result.inserted_line_breaks = result.inserted_line_breaks.saturating_add(1);
            result.separators.push(TextSeparator {
                page_index,
                after_source_ordinal: after,
                before_source_ordinal: before,
                text: "\n".to_owned(),
                origin: SeparatorOrigin::GeometryLineBreak,
            });
        }
        append_line(page_index, &line.glyphs, baseline, &mut result);
    }
    result
}

fn cluster_lines<'a>(glyphs: Vec<&'a PositionedGlyph>, baseline: [f64; 2]) -> Vec<Line<'a>> {
    let mut lines: Vec<Line<'a>> = Vec::new();
    for glyph in glyphs {
        let normal = normal_projection(glyph, baseline);
        let page_scale = projected_advance(glyph, baseline)
            .abs()
            .max(glyph.font_size.abs())
            .max(1.0);
        if let Some(line) = lines.last_mut() {
            let tolerance = line.max_font_size.max(page_scale) * 0.5;
            if (normal - line.normal_center).abs() <= tolerance {
                line.normal_center = (line.normal_center + normal) * 0.5;
                line.max_font_size = line.max_font_size.max(page_scale);
                line.glyphs.push(glyph);
                continue;
            }
        }
        lines.push(Line {
            glyphs: vec![glyph],
            normal_center: normal,
            max_font_size: page_scale,
        });
    }
    lines
}

fn append_line(
    page_index: usize,
    glyphs: &[&PositionedGlyph],
    baseline: [f64; 2],
    result: &mut AutoLayoutResult,
) {
    let mut previous: Option<&PositionedGlyph> = None;
    for glyph in glyphs {
        if let Some(last) = previous {
            let gap = along_projection(glyph, baseline) - glyph_end(last, baseline);
            let scale = projected_advance(last, baseline)
                .abs()
                .max(last.font_size.abs() * 0.5)
                .max(glyph.font_size.abs() * 0.5)
                .max(1.0);
            let normalized_gap = gap / scale;
            let left = last.unicode.chars().next_back();
            let right = glyph.unicode.chars().next();
            if (should_insert_space(left, right, normalized_gap)
                || has_layout_word_gap(
                    &last.unicode,
                    &glyph.unicode,
                    gap,
                    last.font_size.abs().max(glyph.font_size.abs()),
                ))
                && !result.text.ends_with(char::is_whitespace)
                && !glyph.unicode.starts_with(char::is_whitespace)
            {
                result.text.push(' ');
                result.inserted_spaces += 1;
                result.separators.push(TextSeparator {
                    page_index,
                    after_source_ordinal: Some(last.source_ordinal),
                    before_source_ordinal: Some(glyph.source_ordinal),
                    text: " ".to_owned(),
                    origin: SeparatorOrigin::GeometrySpace,
                });
            } else if (0.15..=0.35).contains(&normalized_gap)
                && left.is_some_and(is_word_character)
                && right.is_some_and(is_word_character)
            {
                result.ambiguous_boundaries += 1;
            }
        }
        append_explicit_text(&mut result.text, &glyph.unicode);
        previous = Some(glyph);
    }
}

fn append_explicit_text(output: &mut String, text: &str) {
    for character in text.chars() {
        if is_cjk_compatibility(character) {
            for normalized in character.to_string().nfkc() {
                append_character(output, normalized);
            }
        } else {
            append_character(output, character);
        }
    }
}

fn append_character(output: &mut String, character: char) {
    if character.is_whitespace() && output.ends_with(char::is_whitespace) {
        return;
    }
    output.push(character);
}

fn is_cjk_compatibility(character: char) -> bool {
    matches!(u32::from(character), 0x2e80..=0x2fdf | 0xf900..=0xfaff)
}

/// Layout IR keeps source spans verbatim and infers separators between them.
/// PDF producers commonly encode a word space as a ~0.25 em TJ displacement.
pub(crate) fn has_layout_word_gap(left: &str, right: &str, gap: f64, em: f64) -> bool {
    let (Some(left), Some(right)) = (left.chars().next_back(), right.chars().next()) else {
        return false;
    };
    if left.is_whitespace()
        || right.is_whitespace()
        || (is_cjk(left) && is_cjk(right))
        || is_closing_punctuation(right)
        || is_opening_punctuation(left)
    {
        return false;
    }
    let threshold = if is_cjk(left) || is_cjk(right) {
        0.25
    } else {
        0.15
    };
    gap > em.abs().max(1.0) * threshold
}

fn should_insert_space(left: Option<char>, right: Option<char>, gap: f64) -> bool {
    let (Some(left), Some(right)) = (left, right) else {
        return false;
    };
    if left.is_whitespace() || right.is_whitespace() {
        return false;
    }
    if is_cjk(left) && is_cjk(right) {
        return false;
    }
    if is_closing_punctuation(right) || is_opening_punctuation(left) {
        return false;
    }
    if is_word_character(left) && is_word_character(right) {
        let threshold = if is_cjk(left) || is_cjk(right) {
            0.5
        } else {
            0.35
        };
        return gap > threshold;
    }
    gap > 0.6
}

fn has_multi_column_or_severe_overlap(lines: &[Line<'_>], baseline: [f64; 2]) -> bool {
    lines.iter().any(|line| {
        let mut glyphs = line.glyphs.clone();
        glyphs.sort_by(|left, right| {
            along_projection(left, baseline)
                .total_cmp(&along_projection(right, baseline))
                .then_with(|| left.source_ordinal.cmp(&right.source_ordinal))
        });
        glyphs.windows(2).any(|pair| {
            let gap = along_projection(pair[1], baseline) - glyph_end(pair[0], baseline);
            let scale = projected_advance(pair[0], baseline)
                .abs()
                .max(pair[0].font_size.abs() * 0.5)
                .max(1.0);
            let normalized = gap / scale;
            !normalized.is_finite() || !(-1.0..=8.0).contains(&normalized)
        })
    })
}

// An ambiguous column order does not make local word gaps ambiguous.
// Preserve stream order, and record each inferred boundary separately.
fn source_with_separators(page_index: usize, glyphs: &[&PositionedGlyph]) -> AutoLayoutResult {
    let mut result = AutoLayoutResult {
        reading_order_ambiguous: true,
        ambiguous_boundaries: 1,
        ..AutoLayoutResult::default()
    };
    let mut ordered = glyphs.to_vec();
    ordered.sort_by_key(|glyph| glyph.source_ordinal);
    append_explicit_text(&mut result.text, &ordered[0].unicode);
    for (index, pair) in ordered.windows(2).enumerate() {
        let (left, right) = (pair[0], pair[1]);
        let baseline = left.baseline;
        let em = left.font_size.abs().max(right.font_size.abs()).max(1.0);
        let gap = along_projection(right, baseline) - glyph_end(left, baseline);
        let dy = (normal_projection(right, baseline) - normal_projection(left, baseline)).abs();
        // Large TeX delimiters are placed above the surrounding baseline.
        let delimiter = |g: &PositionedGlyph| {
            g.text_origin == crate::TextOrigin::FontFallback
                && matches!(g.unicode.as_str(), "(" | ")" | "{" | "}" | "[" | "]")
        };
        let inline = (delimiter(left) || delimiter(right)) && dy <= em && gap.abs() < 0.5 * em;
        let boundary = if (left.rotation_bucket != right.rotation_bucket
            || (dy > 0.65 * em && !inline)
            || (dy > 0.4 * em && gap < -0.5 * em)
            || gap < -em
            || gap > 12.0 * em)
            && !result.text.ends_with('\n')
        {
            result.inserted_line_breaks += 1;
            Some(('\n', SeparatorOrigin::GeometryLineBreak))
        } else if has_layout_word_gap(&left.unicode, &right.unicode, gap, em)
            || (left.unicode == ":" && right.unicode == "." && gap > 0.4 * em)
            || numeric_annotation(left, &ordered[index + 1..], dy)
        {
            result.inserted_spaces += 1;
            Some((' ', SeparatorOrigin::GeometrySpace))
        } else {
            None
        };
        if let Some((ch, origin)) = boundary {
            result.text.push(ch);
            result.separators.push(TextSeparator {
                page_index,
                after_source_ordinal: Some(left.source_ordinal),
                before_source_ordinal: Some(right.source_ordinal),
                text: ch.to_string(),
                origin,
            });
        }
        append_explicit_text(&mut result.text, &right.unicode);
    }
    result
}

// A smaller delta may touch the value it annotates. Require a directional
// arrow after the number so ordinary exponents remain attached.
fn numeric_annotation(left: &PositionedGlyph, tail: &[&PositionedGlyph], dy: f64) -> bool {
    let right = tail[0];
    if right.font_size >= left.font_size * 0.8
        || dy < left.font_size * 0.05
        || !left.unicode.ends_with(|c: char| c.is_ascii_digit())
        || !right.unicode.starts_with(|c: char| c.is_ascii_digit())
    {
        return false;
    }
    for glyph in tail.iter().take(12) {
        if matches!(glyph.unicode.as_str(), "↑" | "↓") {
            return true;
        }
        if !glyph
            .unicode
            .chars()
            .all(|c| c.is_ascii_digit() || c == '.')
        {
            return false;
        }
    }
    false
}

fn content_order_fallback(
    glyphs: &[&PositionedGlyph],
    reading_order_ambiguous: bool,
) -> AutoLayoutResult {
    let mut ordered = glyphs.to_vec();
    ordered.sort_by_key(|glyph| glyph.source_ordinal);
    let mut text = String::new();
    for glyph in ordered {
        append_explicit_text(&mut text, &glyph.unicode);
    }
    AutoLayoutResult {
        text,
        reading_order_ambiguous,
        ambiguous_boundaries: usize::from(reading_order_ambiguous),
        ..AutoLayoutResult::default()
    }
}

fn along_projection(glyph: &PositionedGlyph, baseline: [f64; 2]) -> f64 {
    glyph.origin[0] * baseline[0] + glyph.origin[1] * baseline[1]
}

fn normal_projection(glyph: &PositionedGlyph, baseline: [f64; 2]) -> f64 {
    glyph.origin[0] * -baseline[1] + glyph.origin[1] * baseline[0]
}

fn projected_advance(glyph: &PositionedGlyph, baseline: [f64; 2]) -> f64 {
    glyph.advance[0] * baseline[0] + glyph.advance[1] * baseline[1]
}

fn glyph_end(glyph: &PositionedGlyph, baseline: [f64; 2]) -> f64 {
    along_projection(glyph, baseline) + projected_advance(glyph, baseline)
}

fn is_word_character(character: char) -> bool {
    character.is_alphanumeric() || matches!(character, '_' | '\'' | '’')
}

fn is_cjk(character: char) -> bool {
    matches!(
        u32::from(character),
        0x2e80..=0x2fdf
            | 0x3040..=0x30ff
            | 0x31f0..=0x31ff
            | 0x3400..=0x4dbf
            | 0x4e00..=0x9fff
            | 0xac00..=0xd7af
            | 0xf900..=0xfaff
            | 0x20000..=0x323af
    )
}

fn is_closing_punctuation(character: char) -> bool {
    matches!(
        character,
        '.' | ',' | ';' | ':' | '!' | '?' | ')' | ']' | '}' | '，' | '。' | '！' | '？' | '：'
    )
}

fn is_opening_punctuation(character: char) -> bool {
    matches!(character, '(' | '[' | '{' | '（' | '「' | '『' | '【')
}
