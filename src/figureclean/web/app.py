"""Upload -> options dialog -> packaged CLI -> preview and download."""

import streamlit as st
from figureclean.web.ui import render


def main():
    st.set_page_config(page_title="FigureClean", page_icon="◈", layout="wide")
    st.markdown(
        """<style>
    .block-container {max-width:1100px;padding-top:3rem}
    h1 {font-family:Georgia,serif;font-weight:400!important;letter-spacing:-2px;font-size:3.5rem!important}
    [data-testid="stFileUploaderDropzoneInstructions"] {display:none}
    [data-testid="stFileUploaderDropzone"] {min-height:0;padding:0.6rem;border:0;background:transparent;justify-content:flex-start}
    [data-testid="stDialog"] [role="dialog"] {max-height:92vh;overflow:auto}
    </style>""",
        unsafe_allow_html=True,
    )
    st.caption("FIGURECLEAN / 科研图形整理")
    st.title("保留图形，理清结构。")
    st.link_button("Open interactive Composer · 自由拼图", "http://127.0.0.1:8765")
    st.caption("上传 PDF，设置清理参数，预览并下载可编辑 AI。")
    mode = st.radio("功能", ["PDF → AI", "PDF 拼图", "尺寸与字体"], horizontal=True, label_visibility="collapsed")
    if mode == "PDF 拼图":
        from figureclean.web.compose_ui import render as render_compose

        render_compose()
    elif mode == "尺寸与字体":
        from figureclean.web.scaling_ui import render as render_scaling

        render_scaling()
    else:
        render()


if __name__ == "__main__":
    main()
