import io

import pikepdf
import pytest


@pytest.fixture
def make_pdf():
    def create(content, width=200, height=200, resources=None):
        pdf = pikepdf.new()
        page = pdf.add_blank_page(page_size=(width, height))
        page.Contents = pdf.make_stream(content.encode() if isinstance(content, str) else content)
        page.Resources = resources or pikepdf.Dictionary()
        buffer = io.BytesIO()
        pdf.save(buffer)
        return buffer.getvalue()

    return create
