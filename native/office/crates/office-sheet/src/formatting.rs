use calamine::{ExcelDateTime, ExcelDateTimeType};
use serde_json::Value;

pub(super) fn builtin(id: u32) -> String {
    match id {
        0 => "General",
        1 => "0",
        2 => "0.00",
        3 => "#,##0",
        4 => "#,##0.00",
        9 => "0%",
        10 => "0.00%",
        11 => "0.00E+00",
        14 => "mm-dd-yy",
        15 => "d-mmm-yy",
        16 => "d-mmm",
        17 => "mmm-yy",
        18 => "h:mm AM/PM",
        19 => "h:mm:ss AM/PM",
        20 => "h:mm",
        21 => "h:mm:ss",
        22 => "m/d/yy h:mm",
        45 => "mm:ss",
        46 => "[h]:mm:ss",
        49 => "@",
        _ => return format!("builtin:{id}"),
    }
    .into()
}
#[derive(Clone, Copy)]
enum FormatChar {
    Code(char),
    Literal(char),
}

fn format_chars(format: &str) -> Option<Vec<FormatChar>> {
    let mut chars = format.chars();
    let mut quoted = false;
    let mut output = Vec::new();
    while let Some(ch) = chars.next() {
        match ch {
            '"' => quoted = !quoted,
            '\\' => output.push(FormatChar::Literal(chars.next()?)),
            ch if quoted => output.push(FormatChar::Literal(ch)),
            ch => output.push(FormatChar::Code(ch)),
        }
    }
    (!quoted).then_some(output)
}

pub(super) fn is_date(format: &str, value: f64) -> bool {
    if !format.bytes().any(|c| c.is_ascii_alphabetic()) {
        return false;
    }
    let Some(chars) = format_chars(format) else {
        return false;
    };
    let code: String = chars
        .iter()
        .filter_map(|ch| match ch {
            FormatChar::Code(ch) => Some(ch.to_ascii_lowercase()),
            FormatChar::Literal(_) => None,
        })
        .collect();
    if code.contains(['[', ']']) {
        return false;
    }
    let sections: Vec<_> = code.split(';').collect();
    let date = match sections.as_slice() {
        [only] => *only,
        [positive, negative] => {
            if value < 0.0 {
                *negative
            } else {
                *positive
            }
        }
        [positive, negative, zero] | [positive, negative, zero, _] => {
            if value == 0.0 {
                *zero
            } else if value < 0.0 {
                *negative
            } else {
                *positive
            }
        }
        _ => return false,
    };
    let date = date.replace("am/pm", "").replace("a/p", "");
    let date = date
        .rsplit_once('.')
        .map_or(date.as_str(), |(main, fraction)| {
            if main.ends_with('s') && !fraction.is_empty() && fraction.bytes().all(|ch| ch == b'0')
            {
                main
            } else {
                &date
            }
        });
    date.contains(['y', 'm', 'd', 'h', 's'])
        && date.chars().all(|ch| {
            matches!(
                ch,
                'y' | 'm' | 'd' | 'h' | 's' | ' ' | '-' | '/' | ':' | '.' | ','
            )
        })
}

fn numeric_pattern(format: &str) -> Option<(String, String, String)> {
    let chars = format_chars(format)?;
    let start = chars
        .iter()
        .position(|ch| matches!(ch, FormatChar::Code(_)))?;
    let end = chars
        .iter()
        .rposition(|ch| matches!(ch, FormatChar::Code(_)))?;
    let literal = |chars: &[FormatChar]| {
        chars
            .iter()
            .map(|ch| match ch {
                FormatChar::Literal(ch) => *ch,
                FormatChar::Code(_) => unreachable!("outside numeric pattern"),
            })
            .collect::<String>()
    };
    let pattern = chars[start..=end]
        .iter()
        .map(|ch| match ch {
            FormatChar::Code(ch) => Some(*ch),
            FormatChar::Literal(_) => None,
        })
        .collect::<Option<String>>()?;
    Some((
        literal(&chars[..start]),
        pattern,
        literal(&chars[end + 1..]),
    ))
}
pub(super) fn display(
    raw: &Value,
    kind: &str,
    format: &str,
    date1904: bool,
) -> (String, bool, Option<String>) {
    let basic = match raw {
        Value::Null => String::new(),
        Value::String(s) => s.clone(),
        Value::Bool(b) => if *b { "true" } else { "false" }.into(),
        _ => raw
            .as_f64()
            .map(|n| n.to_string())
            .unwrap_or_else(|| raw.to_string()),
    };
    let Some(n) = raw.as_f64() else {
        return (basic.clone(), true, (kind == "datetime").then_some(basic));
    };
    if kind == "datetime" {
        if !n.is_finite() || !(0.0..=2_958_465.999_99).contains(&n) {
            return (basic, false, None);
        }
        let (y, m, d, h, mi, s, ms) =
            ExcelDateTime::new(n, ExcelDateTimeType::DateTime, date1904).to_ymd_hms_milli();
        let iso = format!("{y:04}-{m:02}-{d:02}T{h:02}:{mi:02}:{s:02}.{ms:03}");
        let display = match format.to_ascii_lowercase().as_str() {
            "yyyy-mm-dd" => Some(format!("{y:04}-{m:02}-{d:02}")),
            "mm-dd-yy" => Some(format!("{m:02}-{d:02}-{:02}", y % 100)),
            "yyyy-mm-dd hh:mm:ss" => Some(format!("{y:04}-{m:02}-{d:02} {h:02}:{mi:02}:{s:02}")),
            "h:mm" => Some(format!("{h}:{mi:02}")),
            "h:mm:ss" => Some(format!("{h}:{mi:02}:{s:02}")),
            _ => None,
        };
        return (
            display.clone().unwrap_or_else(|| iso.clone()),
            display.is_some(),
            Some(iso),
        );
    }
    if matches!(format, "General" | "@") {
        return (basic, true, None);
    }
    let Some((prefix, pattern, suffix)) = numeric_pattern(format) else {
        return (basic, false, None);
    };
    let percent = pattern.ends_with('%');
    let pattern = pattern.strip_suffix('%').unwrap_or(&pattern);
    let (integer, fraction) = pattern.split_once('.').unwrap_or((pattern, ""));
    let grouped = matches!(integer, "#,##0" | "#,###");
    if integer.is_empty()
        || (!grouped && !integer.bytes().all(|ch| matches!(ch, b'0' | b'#')))
        || !fraction.bytes().all(|ch| ch == b'0')
        || fraction.len() > 15
        || pattern.ends_with('.')
    {
        return (basic, false, None);
    }
    let value = if percent { n * 100.0 } else { n };
    if !value.is_finite() {
        return (basic, false, None);
    }
    let magnitude = value.abs();
    let decimals = fraction.len();
    let rendered = format!("{magnitude:.decimals$}");
    let (digits, fraction) = rendered.split_once('.').unwrap_or((&rendered, ""));
    let mut display = String::new();
    if value < 0.0 {
        display.push('-');
    }
    display.push_str(&prefix);
    let required_digits = integer.bytes().filter(|&ch| ch == b'0').count();
    let digits = if required_digits == 0 && digits == "0" {
        ""
    } else {
        digits
    };
    display.extend(std::iter::repeat_n(
        '0',
        required_digits.saturating_sub(digits.len()),
    ));
    if grouped {
        for (offset, digit) in digits.bytes().enumerate() {
            if offset != 0 && (digits.len() - offset) % 3 == 0 {
                display.push(',');
            }
            display.push(char::from(digit));
        }
    } else {
        display.push_str(digits);
    }
    if !fraction.is_empty() {
        display.push('.');
        display.push_str(fraction);
    }
    if percent {
        display.push('%');
    }
    display.push_str(&suffix);
    (display, true, None)
}
