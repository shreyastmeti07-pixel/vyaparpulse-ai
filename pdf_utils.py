"""Minimal, dependency-free PDF 1.4 generator for GST invoices and reports."""


def _pdf_escape(text: str) -> str:
    safe = (
        str(text or "")
        .replace("₹", "Rs. ")
        .replace("×", "x")
        .replace("•", "-")
        .replace("—", "-")
    )
    safe = safe.encode("latin-1", "replace").decode("latin-1")
    return safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_text_pdf(title: str, subtitle: str, lines: list[tuple[str, bool]]) -> bytes:
    """Build a clean single/multi-page A4 PDF from (text, is_bold) lines."""
    page_width, page_height = 595, 842
    margin_x, top_y, bottom_y, line_h = 44, 795, 48, 16

    pages_ops: list[list[str]] = []
    current_ops: list[str] = []
    y = top_y

    def add_header(ops: list[str]) -> int:
        ops.append("BT")
        ops.append("/F2 15 Tf")
        ops.append(f"{margin_x} {top_y} Td")
        ops.append(f"({_pdf_escape(title)}) Tj")
        ops.append("ET")

        ops.append("BT")
        ops.append("/F1 9 Tf")
        ops.append(f"{margin_x} {top_y - 18} Td")
        ops.append(f"({_pdf_escape(subtitle)}) Tj")
        ops.append("ET")

        ops.append(f"{margin_x} {top_y - 28} m {page_width - margin_x} {top_y - 28} l S")
        return top_y - 48

    y = add_header(current_ops)

    for text, is_bold in lines:
        if y < bottom_y:
            pages_ops.append(current_ops)
            current_ops = []
            y = add_header(current_ops)

        if text == "---":
            current_ops.append(f"{margin_x} {y + 4} m {page_width - margin_x} {y + 4} l S")
            y -= 10
            continue

        font = "/F2" if is_bold else "/F1"
        size = 10 if is_bold else 9
        current_ops.append("BT")
        current_ops.append(f"{font} {size} Tf")
        current_ops.append(f"{margin_x} {y} Td")
        current_ops.append(f"({_pdf_escape(text[:98])}) Tj")
        current_ops.append("ET")
        y -= line_h

    pages_ops.append(current_ops)

    objects: list[bytes] = []
    # 1: Catalog, 2: Pages, 3: F1 Helvetica, 4: F2 Helvetica-Bold
    page_obj_ids = []
    content_obj_ids = []
    next_id = 5
    for _ in pages_ops:
        page_obj_ids.append(next_id)
        content_obj_ids.append(next_id + 1)
        next_id += 2

    kids_str = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    objects.append(f"2 0 obj\n<< /Type /Pages /Kids [{kids_str}] /Count {len(page_obj_ids)} >>\nendobj\n".encode("latin-1"))
    objects.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")
    objects.append(b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>\nendobj\n")

    for pid, cid, ops in zip(page_obj_ids, content_obj_ids, pages_ops):
        stream = "\n".join(ops).encode("latin-1", "replace")
        page_dict = (
            f"{pid} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {page_width} {page_height}] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {cid} 0 R >>\nendobj\n"
        ).encode("latin-1")
        content_dict = (
            f"{cid} 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("latin-1")
            + stream
            + b"\nendstream\nendobj\n"
        )
        objects.append(page_dict)
        objects.append(content_dict)

    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(out))
        out.extend(obj)

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    out.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1")
    )
    return bytes(out)
