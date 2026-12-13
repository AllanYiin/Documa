use lingxi_core::number_patterns::NumberPatternSettings;
use lingxi_core::Segmenter;
use serde::Deserialize;

const ASSETS: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/../../assets");

#[derive(Deserialize)]
struct Gold {
    sentences: Vec<Sentence>,
}

#[derive(Deserialize)]
struct Sentence {
    text: String,
    words: Vec<String>,
    pos: Vec<String>,
}

#[test]
fn numeric_candidates_preserve_words_pos_and_original_byte_spans() {
    if !std::path::Path::new(ASSETS).join("dict.bin").is_file() {
        eprintln!("real assets unavailable; whole-word matcher tests remain enabled");
        return;
    }
    let settings: NumberPatternSettings = serde_json::from_str(
        r#"{
            "numberPatterns": [{"pattern":"[@number]個"},{"pattern":"[@number]名"},{"pattern":"[@number]年","pos":"Nd"},{"pattern":"[@number]樓","pos":"Nc"}],
            "segmentationExclusions": [{"word":"百年好合","pattern":"[@number]年","protectWhole":true}]
        }"#,
    )
    .unwrap();
    let legacy = lingxi_core::parse_user_dict("百年好合 20 VH");
    let segmenter = Segmenter::from_asset_dir_with_user_dict(ASSETS, &legacy)
        .expect("load the real acceptance-test assets")
        .with_number_patterns(settings)
        .unwrap();
    let gold: Gold =
        serde_json::from_str(include_str!("../../../tests/golden/number-patterns.json")).unwrap();
    for sample in gold.sentences {
        let tokens = segmenter.tokenize(&sample.text);
        let mut cursor = 0;
        for token in &tokens {
            assert_eq!(token.byte_start, cursor, "{}", sample.text);
            cursor = token.byte_end;
        }
        assert_eq!(cursor, sample.text.len());
        let words: Vec<_> = tokens
            .iter()
            .map(|token| &sample.text[token.byte_start..token.byte_end])
            .collect();
        assert_eq!(words, sample.words, "boundaries: {}", sample.text);
        let pos: Vec<_> = tokens
            .iter()
            .map(|token| segmenter.tag_name(token.tag))
            .collect();
        assert_eq!(pos, sample.pos, "POS: {}", sample.text);
        assert_eq!(segmenter.cut(&sample.text), words);
    }
    for text in [
        "10樓",
        "12樓",
        "一三樓",
        "一二樓",
        "一樓",
        "一百樓",
        "七樓",
        "三四樓",
        "三樓",
        "805樓",
    ] {
        let (tokens, trace) = segmenter.tokenize_with_trace(text);
        assert_eq!(tokens.len(), 1, "{text}");
        assert_eq!((tokens[0].byte_start, tokens[0].byte_end), (0, text.len()));
        assert_eq!(segmenter.tag_name(tokens[0].tag), "Nc", "{text}");
        assert!(
            trace
                .iter()
                .any(|rule| rule.rule_id == lingxi_core::rules::POST_NUMBER_PATTERN),
            "{text}"
        );
    }
    let plain = Segmenter::from_asset_dir(ASSETS).unwrap();
    for text in [
        "她寫了2024年報告。",
        "3D列印",
        "三個月",
        "abc@example.com",
        "一切十分清楚",
    ] {
        assert_eq!(segmenter.cut(text), plain.cut(text), "{text}");
    }
    assert_eq!(segmenter.cut("甲買取1.2e-3個"), ["甲", "買取", "1.2e-3個"]);
    assert!(!segmenter.cut("1,23個").contains(&"23個"));
    for text in ["第一名", "第1名", "第1,234名", "−1,234名", "－三名", "-3名"] {
        let tokens = segmenter.tokenize(text);
        assert_eq!(segmenter.cut(text), [text], "{text}");
        assert_eq!(segmenter.tag_name(tokens[0].tag), "Neu", "{text}");
    }
    for (text, expected) in [
        ("10-3名", vec!["10", "-", "3名"]),
        ("10 −3名", vec!["10", " ", "−", "3名"]),
        ("10個−3個", vec!["10個", "−", "3個"]),
        ("10--3名", vec!["10", "-", "-3名"]),
        ("(-3名)", vec!["(", "-3名", ")"]),
        ("虧損-3個", vec!["虧損", "-3個"]),
    ] {
        assert_eq!(segmenter.cut(text), expected, "{text}");
    }
    for text in [
        "1.5名",
        "1,23名",
        "三點五名",
        "1.2e-3名",
        "one point five名",
    ] {
        assert!(
            !segmenter
                .cut_with_trace(text)
                .1
                .iter()
                .any(|trace| trace.rule_id == "post.number_pattern"),
            "{text}"
        );
    }
    assert_eq!(plain.cut("−3"), ["−3"]);
    assert_eq!(plain.cut("10−3"), ["10", "−", "3"]);
    let classifiers = [plain.cut("一匹"), plain.cut("一支")];

    let integer = plain
        .with_number_patterns(
            serde_json::from_str(
                r#"{"numberFormat":"integerOnly","numberPatterns":[{"pattern":"[@number]個"}]}"#,
            )
            .unwrap(),
        )
        .unwrap();
    assert_eq!(integer.cut("1,234個"), ["1,234個"]);
    assert_eq!(integer.cut("1.5個"), ["1.5", "個"]);

    let physical = integer
        .with_number_patterns(
            serde_json::from_str(
                r#"{
                "numberFormat":"integerOnly",
                "measurementUnits":[
                    {"unit":"斤","category":"weight"},
                    {"unit":"克拉","category":"weight"},
                    {"unit":"kg","category":"weight"},
                    {"unit":"公分","category":"length"},
                    {"unit":"cm","category":"length"},
                    {"unit":"m","category":"length"},
                    {"unit":"品脫","category":"volume"},
                    {"unit":"mL","category":"volume"},
                    {"unit":"m³","category":"volume"},
                    {"unit":"m3","category":"volume"},
                    {"unit":"m^3","category":"volume"},
                    {"unit":"fl oz","category":"volume"},
                    {"unit":"fl. oz.","category":"volume"},
                    {"unit":"美元","category":"currency"},
                    {"unit":"焦耳","category":"science"},
                    {"unit":"莫爾","category":"science"},
                    {"unit":"匹馬","category":"count"},
                    {"unit":"匹布","category":"count"}
                ],
                "segmentationExclusions":[{"word":"一斤半","pattern":"[@number]斤"}]
            }"#,
            )
            .unwrap(),
        )
        .unwrap();
    for word in [
        "一斤",
        "一品脫",
        "一克拉",
        "0.5克拉",
        "1,234斤",
        "3.5公分",
        "2.5 kg",
        "2.5 kg",
        "3.5 cm",
        "250mL",
        "2 fl oz",
        "2 fl. oz.",
        "2 fl oz",
        "2 m³",
        "2m3",
        "2m^3",
        "12.5美元",
        "3焦耳",
        "0.5莫爾",
        "三匹馬",
        "兩匹布",
    ] {
        assert_eq!(physical.cut(word), [word]);
        let (tokens, trace) = physical.tokenize_with_trace(word);
        assert_eq!(physical.tag_name(tokens[0].tag), "Neu", "{word}");
        assert!(
            trace
                .iter()
                .any(|item| item.rule_id == "post.measurement_unit"),
            "{word}"
        );
    }
    assert_eq!([physical.cut("一匹"), physical.cut("一支")], classifiers);
    let text = "量測結果\n\n本次採樣 2m³，結果穩定。";
    let summary = physical.extract_summary(text, 1);
    let quantities: Vec<_> = summary.blocks[1]
        .signals
        .spans
        .iter()
        .filter(|span| matches!(span.kind, lingxi_core::summary::SignalKind::Quantity))
        .map(|span| &text[span.byte_start..span.byte_end])
        .collect();
    assert_eq!(quantities, ["2m³"]);
    for text in [
        "2.5kgABC",
        "2 fl ozABC",
        "2 fl. oz.ABC",
        "2m²",
        "2m3ABC",
        "1.5匹馬",
        "一斤半",
    ] {
        assert!(
            !physical
                .cut_with_trace(text)
                .1
                .iter()
                .any(|item| item.rule_id == "post.measurement_unit"),
            "{text}"
        );
    }

    use lingxi_core::{NumberDecision, NumberReason, NumberRuleKind};
    let excluded = physical.analyze_numbers("一斤半");
    assert!(excluded.candidates.iter().any(|candidate| {
        candidate.decision == NumberDecision::Blocked
            && candidate.reason_code == NumberReason::InferenceExclusion
    }));
    assert!(!excluded
        .tokens
        .iter()
        .any(|token| { token.rule_kind == Some(NumberRuleKind::Measurement) }));

    let settings =
        serde_json::from_str(r#"{"numberPatterns":[{"pattern":"[@number]kg","pos":"Nc"}]}"#)
            .unwrap();
    let overlapping = physical.with_number_patterns(settings).unwrap();
    let diagnosis = overlapping.analyze_numbers("😀2kg");
    let winner = diagnosis
        .tokens
        .iter()
        .find(|token| token.word == "2kg")
        .unwrap();
    assert_eq!(
        (
            winner.byte_start,
            winner.byte_end,
            winner.tag,
            winner.rule_kind
        ),
        (4, 7, "Nc", Some(NumberRuleKind::Pattern))
    );
    let selected: Vec<_> = diagnosis
        .candidates
        .iter()
        .filter(|candidate| candidate.decision == NumberDecision::Selected)
        .collect();
    assert_eq!(selected.len(), 1);
    assert_eq!(
        winner.rule_id.as_deref(),
        Some(selected[0].rule_id.as_str())
    );
    assert!(diagnosis.candidates.iter().any(|candidate| {
        candidate.rule_kind == NumberRuleKind::Measurement
            && candidate.decision == NumberDecision::Shadowed
            && candidate.reason_code == NumberReason::PosConflict
    }));
}
