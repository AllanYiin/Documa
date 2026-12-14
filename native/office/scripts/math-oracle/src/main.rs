//! Dev-only independent MTEF checks. No Office files are read.
use std::{env, fs, path::PathBuf};
fn character(c: u8) -> Vec<u8> {
    vec![2, if c.is_ascii_digit() { 136 } else { 131 }, c, 0]
}
fn line(parts: &[Vec<u8>]) -> Vec<u8> {
    [vec![1], parts.concat(), vec![0]].concat()
}
fn template(id: u8, parts: &[Vec<u8>]) -> Vec<u8> {
    [vec![3, id, 0, 0], parts.concat(), vec![0]].concat()
}
fn v3(name: &str) -> Vec<u8> {
    let atom = |v| line(&[character(v)]);
    let parts = match name {
        "char" => character(b'x'),
        "line" => [character(b'x'), character(b'y')].concat(),
        "frac" => template(14, &[atom(b'x'), atom(b'y')]),
        "root" => template(13, &[atom(b'x'), vec![17]]),
        "sub" => [character(b'x'), template(15, &[atom(b'i'), vec![17]])].concat(),
        "sup" => [character(b'x'), template(15, &[vec![17], atom(b'2')])].concat(),
        "matrix" => [
            vec![5, 0, 0, 0, 2, 2, 0, 0],
            atom(b'a'),
            atom(b'b'),
            atom(b'c'),
            atom(b'd'),
            vec![0],
        ]
        .concat(),
        _ => unreachable!(),
    };
    let body = [vec![3, 1, 1, 3, 0, 10], line(&[parts]), vec![0]].concat();
    let mut stream = vec![0; 28];
    stream[0] = 28;
    stream[6] = 2;
    stream[8..12].copy_from_slice(&(body.len() as u32).to_le_bytes());
    stream.extend(body);
    stream
}
fn main() {
    let dir = PathBuf::from(
        env::args_os()
            .nth(1)
            .expect("provide an empty output directory"),
    );
    fs::create_dir_all(&dir).unwrap();
    for (key, tex) in [
        ("char", "x"),
        ("line", "xy"),
        ("frac", r"\frac{x}{y}"),
        ("root", r"\sqrt{x}"),
        ("sub", "x_i"),
        ("sup", "x^2"),
        ("matrix", r"\begin{matrix}a&b\\c&d\end{matrix}"),
    ] {
        let m = mt_tex::parse(tex).unwrap();
        let v5 = mt_mtef::write(&m).into_value();
        let decoded = mt_mtef::parse(&v5).unwrap();
        let old = v3(key);
        let check = docboss_mtef::read(&old).unwrap();
        let linear = docboss_model::linear_text(&check.nodes);
        let expected = match key {
            "frac" => "x/y",
            "root" => "√x",
            "matrix" => "■(a&b@c&d)",
            _ => tex,
        };
        assert_eq!(linear, expected);
        let roundtrip = mt_tex::to_latex(&decoded).value;
        assert_eq!(roundtrip.replace(' ', ""), tex);
        println!("{key} | v3 {linear} | v5 {roundtrip}");
        for (version, stream) in [(3, &old), (5, &v5)] {
            fs::write(dir.join(format!("v{version}-{key}.bin")), stream).unwrap();
            let ole = mt_mtef::create_ole(stream).unwrap();
            fs::write(dir.join(format!("v{version}-{key}.ole")), ole).unwrap();
        }
    }
}
