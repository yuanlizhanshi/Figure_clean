from lxml import etree

SVG = "http://www.w3.org/2000/svg"


def parse_svg(data):
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)
    root = etree.fromstring(data.encode() if isinstance(data, str) else data, parser)
    if root.tag != f"{{{SVG}}}svg" or root.getroottree().docinfo.doctype:
        raise ValueError("Expected SVG without a document type")
    for node in root.iter():
        if not isinstance(node.tag, str):
            continue
        if etree.QName(node).localname in {"script", "foreignObject"}:
            raise ValueError("Active SVG content is not allowed")
        for key, value in node.attrib.items():
            if etree.QName(key).localname.startswith("on"):
                raise ValueError("SVG event handlers are not allowed")
            if etree.QName(key).localname == "href" and not (
                value.startswith("#") or value.startswith("data:image/")
            ):
                raise ValueError("External SVG references are not allowed")
    return root


def stats(root):
    counts = {}
    depth = 0
    for node in root.iter():
        if isinstance(node.tag, str):
            tag = etree.QName(node).localname
            counts[tag] = counts.get(tag, 0) + 1
            depth = max(depth, sum(etree.QName(p).localname == "g" for p in node.iterancestors()))
    return dict(dom_elements=sum(counts.values()), elements=counts, maximum_group_depth=depth)
