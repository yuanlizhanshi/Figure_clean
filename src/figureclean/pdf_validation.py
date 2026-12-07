"""Validate referenced PDF resources before importing editable scenes."""

import io

import pikepdf


class InvalidPDF(ValueError):
    """An input contains a reproducible structural resource error."""

    quality_status = "INVALID_INPUT"

    def __init__(self, issues):
        self.issues = issues
        super().__init__(
            "Invalid PDF resources: "
            + "; ".join(
                f"page {issue['page']}, {issue['scope']}, operator {issue['operator']}: "
                f"undefined {issue['category']} {issue['name']}"
                for issue in issues[:12]
            )
        )


# Shorthand resource names emitted by producers that intend a standard face.
BASE14_ALIASES = {
    "/helv": ("Helvetica", "/WinAnsiEncoding"),
    "/hebo": ("Helvetica-Bold", "/WinAnsiEncoding"),
    "/heit": ("Helvetica-Oblique", "/WinAnsiEncoding"),
    "/hebi": ("Helvetica-BoldOblique", "/WinAnsiEncoding"),
    "/cour": ("Courier", "/WinAnsiEncoding"),
    "/coBo": ("Courier-Bold", "/WinAnsiEncoding"),
    "/coit": ("Courier-Oblique", "/WinAnsiEncoding"),
    "/coBI": ("Courier-BoldOblique", "/WinAnsiEncoding"),
    "/tiro": ("Times-Roman", "/WinAnsiEncoding"),
    "/tibo": ("Times-Bold", "/WinAnsiEncoding"),
    "/tiii": ("Times-Italic", "/WinAnsiEncoding"),
    "/tibi": ("Times-BoldItalic", "/WinAnsiEncoding"),
    "/symb": ("Symbol", None),
    "/zadb": ("ZapfDingbats", None),
}


def _issues(pdf):
    issues = []

    def walk(stream, resources, page, scope, ancestry):
        for index, instruction in enumerate(pikepdf.parse_content_stream(stream)):
            if not isinstance(instruction, pikepdf.ContentStreamInstruction):
                continue
            op = str(instruction.operator)
            if op not in ("Tf", "Do") or not instruction.operands:
                continue
            name = instruction.operands[0]
            category = "/Font" if op == "Tf" else "/XObject"
            target = resources.get(category, {}).get(name)
            if target is None:
                issues.append(dict(page=page, scope=scope, operator=index, category=category, name=str(name)))
            elif op == "Do" and target.get("/Subtype") == "/Form":
                if target.objgen in ancestry:
                    continue
                walk(
                    target,
                    target.get("/Resources", resources),
                    page,
                    scope + "/" + str(name).lstrip("/"),
                    ancestry + (target.objgen,),
                )

    for number, page in enumerate(pdf.pages, 1):
        walk(page, page.get("/Resources", {}), number, "page", ())
    return issues


def validate_pdf_resources(data):
    """Check fonts and invoked forms in their own resource scopes.

    A resource in a sibling Form XObject cannot supply a missing page font.
    Do not guess a font from its resource alias, which has no defined semantics.
    """
    with pikepdf.open(io.BytesIO(data)) as pdf:
        issues = _issues(pdf)
    if issues:
        raise InvalidPDF(issues)


def repair_undefined_fonts(data):
    """Inject standard faces for known Base-14 shorthand aliases only.

    Malformed producers sometimes write ``/helv 12 Tf`` while omitting the
    matching resource entry. Repair is restricted to the fixed alias table and
    every injection is returned so it can be reported.
    """
    with pikepdf.open(io.BytesIO(data)) as pdf:
        repairs = []
        injected = set()

        def inject(resources, page, scope, index, name):
            key = (page, scope, str(name))
            if key in injected:
                return resources.get("/Font", {}).get(name)
            alias = BASE14_ALIASES.get(str(name))
            if alias is None:
                return None
            base, encoding = alias
            font = pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name("/" + base))
            if encoding:
                font.Encoding = pikepdf.Name(encoding)
            font = pdf.make_indirect(font)
            if "/Font" not in resources:
                resources.Font = pikepdf.Dictionary()
            resources.Font[name] = font
            injected.add(key)
            repairs.append(
                dict(
                    page=page,
                    scope=scope,
                    operator=index,
                    name=str(name),
                    base_font=base,
                    encoding=encoding,
                )
            )
            return font

        def walk(stream, resources, page, scope, ancestry):
            for index, instruction in enumerate(pikepdf.parse_content_stream(stream)):
                if not isinstance(instruction, pikepdf.ContentStreamInstruction):
                    continue
                op = str(instruction.operator)
                if op not in ("Tf", "Do") or not instruction.operands:
                    continue
                name = instruction.operands[0]
                category = "/Font" if op == "Tf" else "/XObject"
                target = resources.get(category, {}).get(name)
                if target is None and op == "Tf":
                    target = inject(resources, page, scope, index, name)
                if target is None:
                    continue
                if op == "Do" and target.get("/Subtype") == "/Form":
                    if target.objgen in ancestry:
                        continue
                    walk(
                        target,
                        target.get("/Resources", resources),
                        page,
                        scope + "/" + str(name).lstrip("/"),
                        ancestry + (target.objgen,),
                    )

        for number, page in enumerate(pdf.pages, 1):
            walk(page, page.get("/Resources", {}), number, "page", ())
        if not repairs:
            return data, []
        buffer = io.BytesIO()
        pdf.save(buffer)
        return buffer.getvalue(), repairs
