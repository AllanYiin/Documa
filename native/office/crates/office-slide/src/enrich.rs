use super::*;

#[derive(Clone, Copy)]
struct GroupTransform {
    scale: [f64; 2],
    offset: [f64; 2],
}

impl GroupTransform {
    fn point(self, point: [f64; 2]) -> [f64; 2] {
        [
            self.offset[0] + point[0] * self.scale[0],
            self.offset[1] + point[1] * self.scale[1],
        ]
    }

    fn compose(self, inner: Self) -> Self {
        Self {
            scale: [
                self.scale[0] * inner.scale[0],
                self.scale[1] * inner.scale[1],
            ],
            offset: self.point(inner.offset),
        }
    }
}

#[derive(Clone, Copy)]
enum ShapeSpace {
    Slide,
    Group(Option<GroupTransform>),
}

fn vector(node: &Node, child: &str, names: [&str; 2]) -> Option<[f64; 2]> {
    let node = node.child(child)?;
    let values = [
        node.attr(names[0])?.parse().ok()?,
        node.attr(names[1])?.parse().ok()?,
    ];
    values.into_iter().all(f64::is_finite).then_some(values)
}

fn simple_transform(node: &Node) -> bool {
    node.attr("rot").is_none_or(|value| {
        value
            .parse::<i64>()
            .is_ok_and(|angle| angle.rem_euclid(21_600_000) == 0)
    }) && ["flipH", "flipV"]
        .into_iter()
        .all(|name| matches!(node.attr(name), None | Some("0" | "false")))
}

fn group_transform(group: &Node) -> Option<GroupTransform> {
    let transform = group.child("grpSpPr")?.child("xfrm")?;
    if !simple_transform(transform) {
        return None;
    }
    let [x, y] = vector(transform, "off", ["x", "y"])?;
    let [width, height] = vector(transform, "ext", ["cx", "cy"])?;
    let [child_x, child_y] = vector(transform, "chOff", ["x", "y"])?;
    let [child_width, child_height] = vector(transform, "chExt", ["cx", "cy"])?;
    if width < 0.0 || height < 0.0 || child_width <= 0.0 || child_height <= 0.0 {
        return None;
    }
    let scale = [width / child_width, height / child_height];
    Some(GroupTransform {
        scale,
        offset: [x - child_x * scale[0], y - child_y * scale[1]],
    })
}

fn shapes<'a>(node: &'a Node, space: ShapeSpace, out: &mut Vec<(&'a Node, ShapeSpace)>) {
    for child in &node.children {
        match child.name.as_str() {
            "sp" | "pic" | "graphicFrame" | "cxnSp" => out.push((child, space)),
            "grpSp" => {
                let local = group_transform(child);
                let composed = match space {
                    ShapeSpace::Slide => local,
                    ShapeSpace::Group(parent) => parent
                        .zip(local)
                        .map(|(parent, local)| parent.compose(local)),
                };
                shapes(child, ShapeSpace::Group(composed), out);
            }
            _ => shapes(child, space, out),
        }
    }
}

fn grouped_bbox(shape: &Node, transform: GroupTransform) -> Option<[f64; 4]> {
    let local = shape
        .child("xfrm")
        .or_else(|| shape.child("spPr")?.child("xfrm"))?;
    if !simple_transform(local) {
        return None;
    }
    let [x, y] = vector(local, "off", ["x", "y"])?;
    let [width, height] = vector(local, "ext", ["cx", "cy"])?;
    if width < 0.0 || height < 0.0 {
        return None;
    }
    let [x0, y0] = transform.point([x, y]);
    let [x1, y1] = transform.point([x + width, y + height]);
    let bbox = [x0, y0, x1, y1].map(|coordinate| coordinate / EMU_PER_POINT);
    bbox.into_iter().all(f64::is_finite).then_some(bbox)
}

pub(super) fn enrich_slide(
    package: &OoxmlPackage,
    part: &str,
    slide: &Node,
    unit: &mut LogicalUnit,
    warnings: &mut Vec<Warning>,
    options: &ParseOptions,
    budget: &mut office_core::ParseBudget,
) -> Result<()> {
    let mut nodes = Vec::new();
    shapes(slide, ShapeSpace::Slide, &mut nodes);
    let relationships = package.relationships(part)?;
    let block_by_order: BTreeMap<_, _> = unit
        .blocks
        .iter()
        .enumerate()
        .filter_map(|(index, block)| Some((block.metadata.get("z_order")?.as_u64()?, index)))
        .collect();
    for (index, (node, space)) in nodes.into_iter().enumerate() {
        if let Some(&block_index) = block_by_order.get(&(index as u64 + 1)) {
            let block = &mut unit.blocks[block_index];
            if block.kind != "image" {
                block.text = node.drawing_text();
            }
            if let Some(properties) = node.descendants("cNvPr").first() {
                block
                    .metadata
                    .insert("shape_name".into(), json!(properties.attr("name")));
                block
                    .metadata
                    .insert("alt_text".into(), json!(properties.attr("descr")));
            }
            let mut assets = Vec::new();
            for blip in node.descendants("blip") {
                if let Some(id) = blip.attr("embed")
                    && let Some(target) = package.related_part(part, id)?
                {
                    assets.push(asset_id(&target));
                }
            }
            block.metadata.insert("asset_ids".into(), json!(assets));
            if options.external_links != "ignore" {
                let links: Vec<_> = node.descendants("hlinkClick").iter().filter_map(|link| relationships.iter().find(|r| Some(r.id.as_str()) == link.attr("id"))).map(|r| json!({"relationship_id": r.id, "target": r.target, "external": r.external()})).collect();
                block.metadata.insert("hyperlinks".into(), json!(links));
            }
            let warning = match space {
                ShapeSpace::Group(transform) => {
                    block.bbox = transform.and_then(|transform| grouped_bbox(node, transform));
                    if block.bbox.is_none() {
                        block.metadata.insert("visual".into(), json!(false));
                        Some("Group or child geometry is missing or unsupported.")
                    } else {
                        None
                    }
                }
                ShapeSpace::Slide
                    if node.descendants("xfrm").is_empty() && block.bbox.is_some() =>
                {
                    Some("Shape geometry was inherited from its layout/master or unavailable.")
                }
                ShapeSpace::Slide => None,
            };
            if let Some(message) = warning {
                block.confidence = "inferred".into();
                warnings.push(Warning {
                    code: "INFERRED_GEOMETRY".into(),
                    message: message.into(),
                    context: BTreeMap::from([(
                        "source_ref".into(),
                        json!(block.source_refs.first()),
                    )]),
                });
            }
        }
    }
    for (index, table_node) in slide.descendants("tbl").iter().enumerate() {
        let Some(table) = unit.tables.get_mut(index) else {
            continue;
        };
        let mut cells = Vec::new();
        let mut rows = Vec::new();
        for (r, row) in table_node
            .children
            .iter()
            .filter(|n| n.name == "tr")
            .enumerate()
        {
            let mut values = Vec::new();
            for (c, cell) in row.children.iter().filter(|n| n.name == "tc").enumerate() {
                budget.add_cells(1, &options.limits)?;
                let covered = matches!(cell.attr("hMerge"), Some("1" | "true"))
                    || matches!(cell.attr("vMerge"), Some("1" | "true"));
                let text = cell.drawing_text();
                values.push((!covered && !text.is_empty()).then_some(text.clone()));
                if !covered {
                    let span = |name| {
                        cell.attr(name)
                            .and_then(|v| v.parse::<usize>().ok())
                            .unwrap_or(1)
                    };
                    let (rowspan, colspan) = (span("rowSpan"), span("gridSpan"));
                    if rowspan == 0 || colspan == 0 {
                        return Err(OfficeError::new(
                            "INVALID_TABLE",
                            "Table spans must be positive.",
                            false,
                        ));
                    }
                    office_core::check_limit(
                        rowspan.saturating_mul(colspan),
                        options.limits.max_cells,
                        "table span",
                    )?;
                    cells.push(json!({"row": r + 1, "column": c + 1, "rowspan": rowspan, "colspan": colspan, "text": text, "source_ref": format!("pptx:part:{part}:table:{}:cell:{},{}", index + 1, r + 1, c + 1)}));
                }
            }
            rows.push(values);
        }
        table.rows = rows;
        table.metadata.insert("cells".into(), json!(cells));
        if let Some(block) = unit.blocks.iter_mut().find(|b| b.id == table.block_id) {
            block
                .metadata
                .insert("table_rows".into(), json!(table.rows));
            block.metadata.insert("cells".into(), json!(cells));
            block.text = table
                .rows
                .iter()
                .map(|row| {
                    row.iter()
                        .map(|v| v.as_deref().unwrap_or(""))
                        .collect::<Vec<_>>()
                        .join(" | ")
                })
                .collect::<Vec<_>>()
                .join("\n");
        }
    }
    sort_blocks(&mut unit.blocks);
    let graphics = package.graphics(part, options)?;
    for (index, graphic) in graphics.iter().enumerate() {
        let text = graphic
            .get("text")
            .and_then(|v| v.as_str())
            .map(str::to_owned)
            .unwrap_or_else(|| graphic.to_string());
        budget.add_text(&text, &options.limits)?;
        let mut block = Block::new(
            format!("pptx_s{}_graphic{}", unit.number, index + 1),
            graphic["kind"].as_str().unwrap_or("graphic"),
            text,
            unit.blocks.len() + 1,
            format!(
                "ooxml:part:{}",
                graphic["source_part"].as_str().unwrap_or(part)
            ),
        );
        block.metadata.insert("graphic".into(), graphic.clone());
        unit.blocks.push(block);
    }
    unit.metadata.insert("graphics".into(), json!(graphics));
    Ok(())
}
