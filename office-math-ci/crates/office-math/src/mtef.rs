//! Bounded reader for native equation streams only. Never activate OLE.
use crate::{
    Equations, Occurrence, Source,
    ast::{Expr, Failure},
};
use office_core::{ParseLimits, Result, check_limit};
use office_ooxml::{Node, OoxmlPackage, asset_id};
use serde_json::json;
use std::io::{Cursor, Read};

type Tree = Expr<'static>;
pub(super) enum Error {
    Bad,
    Unknown,
    Limit(office_core::OfficeError),
}
use Error::{Bad, Unknown};
type ReadResult<T> = std::result::Result<T, Error>;

pub fn is_equation(node: &Node) -> bool {
    matches!(node.name.as_str(), "oleObj" | "OLEObject")
        && node
            .attr("progId")
            .or_else(|| node.attr("ProgID"))
            .is_some_and(|s| {
                let s = s.to_ascii_lowercase();
                s == "equation.3"
                    || s.starts_with("equation.dsmt")
                    || s.starts_with("mathtype.")
                    || s == "mathtype"
            })
}

struct Parser<'a> {
    data: &'a [u8],
    v5: bool,
    count: usize,
    limits: &'a ParseLimits,
}
impl Parser<'_> {
    fn take(&mut self, n: usize) -> ReadResult<&[u8]> {
        let (head, rest) = self.data.split_at_checked(n).ok_or(Bad)?;
        self.data = rest;
        Ok(head)
    }
    fn byte(&mut self) -> ReadResult<u8> {
        Ok(self.take(1)?[0])
    }
    fn word(&mut self) -> ReadResult<u16> {
        let s = self.take(2)?;
        Ok(u16::from_le_bytes([s[0], s[1]]))
    }
    fn uint(&mut self) -> ReadResult<u16> {
        match self.byte()? {
            255 => self.word(),
            n => Ok(n.into()),
        }
    }
    fn string(&mut self) -> ReadResult<()> {
        let len = self.data.iter().position(|&b| b == 0).ok_or(Bad)?;
        self.take(len + 1)?;
        Ok(())
    }
    fn prefs(&mut self) -> ReadResult<()> {
        self.byte()?;
        for _ in 0..2 {
            let mut remaining = self.byte()?;
            while remaining > 0 {
                let b = self.byte()?;
                for nibble in [b >> 4, b & 15] {
                    if nibble == 15 && remaining > 0 {
                        remaining -= 1;
                    }
                }
            }
        }
        for _ in 0..self.byte()? {
            if self.uint()? != 0 {
                self.byte()?;
            }
        }
        Ok(())
    }
    fn objects(&mut self, depth: usize) -> ReadResult<Vec<Tree>> {
        check_limit(depth, self.limits.max_math_depth, "MTEF depth").map_err(Error::Limit)?;
        let mut list = Vec::new();
        loop {
            let tag = self.byte()?;
            if tag == 0 {
                return Ok(list);
            }
            self.count += 1;
            check_limit(self.count, self.limits.max_math_nodes, "MTEF records")
                .map_err(Error::Limit)?;
            let kind = if self.v5 { tag } else { tag & 15 };
            let flags = if self.v5 && (1..=5).contains(&kind) {
                self.byte()?
            } else {
                tag >> 4
            };
            if (1..=5).contains(&kind) && flags & 8 != 0 && self.take(2)? == [128, 128] {
                self.take(4)?;
            }
            match kind {
                1 => {
                    if flags & 4 != 0 {
                        self.take(2)?;
                    }
                    if flags & 2 != 0 {
                        return Err(Unknown);
                    }
                    if flags & 1 != 0 {
                        list.push(Expr::Missing);
                    } else {
                        list.push(Expr::Row(self.objects(depth + 1)?));
                    }
                }
                2 => {
                    if (!self.v5 && flags & 2 != 0) || (self.v5 && flags & 0x21 != 0) {
                        return Err(Unknown);
                    }
                    let face = if self.v5 {
                        self.uint()?
                    } else {
                        self.byte()?.into()
                    };
                    let c = char::from_u32(self.word()?.into()).ok_or(Bad)?;
                    if c.is_control()
                        || ('\u{e000}'..='\u{f8ff}').contains(&c)
                        || (!self.v5 && face == 134 && c.is_alphabetic())
                    {
                        return Err(Unknown);
                    }
                    if self.v5 && flags & 4 != 0 {
                        self.byte()?;
                    }
                    if self.v5 && flags & 16 != 0 {
                        self.word()?;
                    }
                    list.push(Expr::Glyph(c));
                }
                3 => {
                    let selector = self.byte()?;
                    let mut variant = u16::from(self.byte()?);
                    if self.v5 && variant & 128 != 0 {
                        variant = (variant & 127) | (u16::from(self.byte()?) << 8);
                    }
                    self.byte()?;
                    let mut args = self.objects(depth + 1)?.into_iter();
                    let a = args.next().ok_or(Bad)?;
                    let b = args.next().ok_or(Bad)?;
                    if args.next().is_some() {
                        return Err(Unknown);
                    }
                    let optional = |v| {
                        if matches!(v, Expr::Missing) {
                            None
                        } else {
                            Some(Box::new(v))
                        }
                    };
                    let result = match (self.v5, selector) {
                        (false, 14) | (true, 11) if variant == 0 => {
                            if matches!(a, Expr::Missing) || matches!(b, Expr::Missing) {
                                return Err(Bad);
                            }
                            Expr::Fraction(Box::new(a), Box::new(b))
                        }
                        (false, 13) | (true, 10) if variant <= 1 => {
                            let degree = optional(b);
                            if matches!(a, Expr::Missing) || degree.is_some() != (variant == 1) {
                                return Err(Bad);
                            }
                            Expr::Root {
                                body: Box::new(a),
                                degree,
                            }
                        }
                        (false, 15) | (true, 27..=29) if !self.v5 || variant == 0 => {
                            let base = list.pop().ok_or(Bad)?;
                            if matches!(base, Expr::Script { .. } | Expr::Missing) {
                                return Err(Unknown);
                            }
                            let (sub, sup) = (optional(a), optional(b));
                            if sub.is_none() && sup.is_none() {
                                return Err(Bad);
                            }
                            if self.v5
                                && (sub.is_some(), sup.is_some())
                                    != (selector != 28, selector != 27)
                            {
                                return Err(Bad);
                            }
                            Expr::Script {
                                base: Box::new(base),
                                sub,
                                sup,
                            }
                        }
                        _ => return Err(Unknown),
                    };
                    list.push(result);
                }
                5 => {
                    self.take(3)?;
                    let r = usize::from(self.byte()?);
                    let c = usize::from(self.byte()?);
                    if r == 0 || c == 0 {
                        return Err(Bad);
                    }
                    check_limit(r * c, self.limits.max_math_nodes, "MTEF cells")
                        .map_err(Error::Limit)?;
                    self.take((r + 1).div_ceil(4) + (c + 1).div_ceil(4))?;
                    let cells = self.objects(depth + 1)?;
                    if cells.len() != r * c {
                        return Err(Bad);
                    }
                    let mut cells = cells.into_iter();
                    let rows = (0..r).map(|_| cells.by_ref().take(c).collect()).collect();
                    list.push(Expr::Grid {
                        rows,
                        aligned: false,
                    });
                }
                8 if self.v5 => {
                    self.uint()?;
                    self.byte()?;
                }
                8 => {
                    self.take(2)?;
                    self.string()?;
                }
                9 => {
                    let n = match self.byte()? {
                        100 => 3,
                        101 => 2,
                        _ => 1,
                    };
                    self.take(n)?;
                }
                10..=14 => (),
                15 if self.v5 => {
                    self.uint()?;
                }
                17 if self.v5 => {
                    self.uint()?;
                    self.string()?;
                }
                18 if self.v5 => self.prefs()?,
                19 if self.v5 => self.string()?,
                _ => return Err(Unknown),
            }
        }
    }
}

pub(super) fn decode(
    bytes: &[u8],
    limits: &ParseLimits,
    format: &mut &'static str,
) -> ReadResult<Tree> {
    let mut ole = cfb::CompoundFile::open(Cursor::new(bytes)).map_err(|_| Bad)?;
    let mut stream = ole.open_stream("/Equation Native").map_err(|_| Bad)?;
    let mut header = [0u8; 28];
    stream.read_exact(&mut header).map_err(|_| Bad)?;
    if header[..2] != [28, 0] {
        return Err(Bad);
    }
    let size = u32::from_le_bytes(header[8..12].try_into().unwrap()) as usize;
    if size < 6 || stream.len() != 28 + size as u64 {
        return Err(Bad);
    }
    check_limit(size, limits.max_math_bytes, "equation stream").map_err(Error::Limit)?;
    let mut data = Vec::new();
    stream
        .take(size as u64)
        .read_to_end(&mut data)
        .map_err(|_| Bad)?;
    if data.len() != size {
        return Err(Bad);
    }
    *format = match data[0] {
        3 => "mtef3",
        5 => "mtef5",
        _ => return Err(Unknown),
    };
    let mut p = Parser {
        data: &data[5..],
        v5: data[0] == 5,
        count: 0,
        limits,
    };
    if p.v5 {
        p.string()?;
        p.byte()?;
    }
    let tree = p.objects(1)?;
    if !p.data.is_empty() || tree.is_empty() {
        return Err(Bad);
    }
    Ok(Expr::Row(tree))
}

impl Equations {
    pub fn add_ole(
        &mut self,
        hash: &str,
        occ: Occurrence<'_>,
        package: &OoxmlPackage,
        limits: &ParseLimits,
    ) -> Result<String> {
        let mut anchor = occ.anchor;
        let embedded = occ.node.attr("id").unwrap_or("");
        let rels = package.relationships(occ.part)?;
        let target = rels
            .iter()
            .find(|r| {
                r.id == embedded && !r.external() && r.relationship_type.ends_with("/oleObject")
            })
            .map(|r| office_ooxml::resolve_target(occ.part, &r.target))
            .transpose()?;
        let mut format = "ole_unknown";
        let decoded = match target {
            Some(ref part)
                if part.starts_with("word/embeddings/") || part.starts_with("ppt/embeddings/") =>
            {
                anchor["embedded_part"] = json!(part);
                match package.get_optional(part) {
                    Some(bytes) => decode(bytes, limits, &mut format),
                    None => Err(Bad),
                }
            }
            _ => Err(Unknown),
        };
        let tree = match decoded {
            Ok(e) => Ok(e),
            Err(Error::Limit(e)) => return Err(e),
            Err(Bad) => Err(Failure::Invalid),
            Err(Unknown) => Err(Failure::Unsupported),
        };
        let preview = anchor
            .get("preview_rel")
            .and_then(|v| v.as_str())
            .and_then(|rid| {
                rels.iter().find(|r| {
                    r.id == rid && !r.external() && r.relationship_type.ends_with("/image")
                })
            })
            .map(|r| office_ooxml::resolve_target(occ.part, &r.target))
            .transpose()?
            .filter(|part| package.get_optional(part).is_some())
            .map(|part| asset_id(&part));
        if let Some(obj) = anchor.as_object_mut() {
            obj.remove("preview_rel");
        }
        self.record(
            hash,
            Source {
                normalized_style: false,
                format,
                display: if occ.display { "display" } else { "inline" },
                part: occ.part,
                locator: occ.locator,
                source_ref: occ.source_ref,
                anchor,
                original: occ.original,
                preview,
            },
            limits,
            tree,
            None,
        )
    }
}
