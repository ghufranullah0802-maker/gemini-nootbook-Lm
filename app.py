"""Study Notebook: a NotebookLM-style app built with Streamlit and Groq."""
import csv
import io
import os

import streamlit as st

import llm
import media
import sources as src

st.set_page_config(page_title="Study Notebook", page_icon="📓", layout="wide")

state = st.session_state
state.setdefault("sources", [])
state.setdefault("results", {})
state.setdefault("chat", [])
state.setdefault("version", 0)  # changes on every new result, to reset widgets


def secret_key():
    try:
        return st.secrets["GROQ_API_KEY"]
    except Exception:
        return os.getenv("GROQ_API_KEY", "")


def sources_changed():
    state.results, state.chat = {}, []


def add_source(name, text):
    if len(text) < 30:
        st.sidebar.warning(f"{name}: no readable text found (scanned PDFs are not supported).")
        return
    if any(s["text"] == text for s in state.sources):
        return
    state.sources.append({"name": name, "text": text})
    sources_changed()


# ---------- Sidebar ----------
with st.sidebar:
    st.title("📓 Study Notebook")
    api_key = secret_key() or st.text_input("Groq API key", type="password",
                                            help="Free key from console.groq.com/keys")
    model = st.selectbox("Model", llm.MODELS)
    language = st.selectbox("Output language", ["English", "Urdu"])
    budget = st.slider("Source tokens per request", 1000, 20000, 3500, 500,
                       help="Keep near 3500 on Groq's free plan (8000 tokens per minute).")

    st.header("Sources")
    files = st.file_uploader("Upload PDF, DOCX, TXT or MD", type=["pdf", "docx", "txt", "md"],
                             accept_multiple_files=True)
    link = st.text_input("Website or YouTube link")
    pasted = st.text_area("Or paste text")
    if st.button("Add sources", type="primary"):
        with st.spinner("Reading..."):
            for f in files or []:
                try:
                    add_source(f.name, src.from_file(f.name, f.getvalue()))
                except Exception as error:
                    st.error(f"{f.name}: {error}")
            if link.strip():
                try:
                    add_source(link.strip()[:60], src.from_url(link.strip()))
                except Exception as error:
                    st.error(f"Link failed: {str(error)[:300]}")
            if pasted.strip():
                add_source(f"Pasted text {len(state.sources) + 1}", src.clean(pasted))

    for i, source in enumerate(state.sources):
        left, right = st.columns([5, 1])
        left.caption(f"{i + 1}. {source['name']} ({len(source['text']):,} characters)")
        if right.button("✕", key=f"remove{i}"):
            state.sources.pop(i)
            sources_changed()
            st.rerun()

if not state.sources:
    st.title("Add a source to begin")
    st.write("Use the sidebar (tap **>>** at the top left on a phone). Then chat with your "
             "material or turn it into study tools.")
    st.stop()

if not api_key:
    st.warning("Enter your Groq API key in the sidebar.")
    st.stop()

_, share = src.build_context(state.sources, budget)
if share < 0.99:
    st.info(f"Your sources are long: each overview reads about {share:.0%} of the text, sampled "
            "from start to end. Chat picks the parts that match your question. "
            "Use fewer or shorter sources for full coverage.")


# ---------- Showing results ----------
def show(feature, result, version):
    data = result["data"]
    if feature in llm.TEXT_TASKS:
        st.markdown(data)
        st.download_button("Download", data, f"{feature}.md", key=f"d{feature}")
    elif feature == "Quiz":
        with st.form(f"quiz{version}"):
            picks = [st.radio(f"**{i}. {q['question']}**", range(len(q["options"])), index=None,
                              format_func=lambda k, q=q: q["options"][k], key=f"q{version}_{i}")
                     for i, q in enumerate(data["questions"], 1)]
            submitted = st.form_submit_button("Check answers")
        if submitted:
            score = sum(p == q["answer"] for p, q in zip(picks, data["questions"]))
            st.subheader(f"Score: {score} / {len(picks)}")
            for i, (p, q) in enumerate(zip(picks, data["questions"]), 1):
                mark = "✅" if p == q["answer"] else "❌"
                st.markdown(f"{mark} **{i}.** {q['options'][q['answer']]}. {q['explanation']}")
    elif feature == "Flashcards":
        for card in data["cards"]:
            with st.expander(card["front"]):
                st.write(card["back"])
    elif feature == "Mind Map":
        dot = media.mind_map_dot(data)
        st.graphviz_chart(dot)
        st.download_button("Download (.dot)", dot, "mindmap.dot")
    elif feature == "Data Table":
        st.table([dict(zip(data["columns"], row)) for row in data["rows"]])
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        # a leading = + - @ can run as a formula in Excel, so neutralise it
        writer.writerows([[("'" + v) if v[:1] in "=+-@" else v for v in row]
                          for row in [data["columns"], *data["rows"]]])
        st.download_button("Download CSV", buffer.getvalue().encode("utf-8-sig"), "table.csv")
    elif feature == "Audio Overview":
        if "file" in result:
            st.audio(result["file"], format="audio/mp3")
            st.download_button("Download MP3", result["file"], "audio_overview.mp3")
        with st.expander("Transcript"):
            for turn in data["turns"]:
                st.markdown(f"**Host {turn['speaker']}:** {turn['text']}")
    else:
        if "file" in result:
            st.video(result["file"])
            st.download_button("Download MP4", result["file"], "video_overview.mp4")
        st.download_button("Download slides (PPTX)", media.make_pptx(data["slides"]), "slides.pptx")
        with st.expander("Slides and narration"):
            for slide in data["slides"]:
                st.markdown(f"**{slide['title']}**")
                st.markdown("\n".join(f"- {b}" for b in slide["bullets"]))
                st.caption(slide["narration"])


def add_media(feature, result, lang):
    bar = st.progress(0.0, "Creating voice and media...")
    try:
        if feature == "Audio Overview":
            result["file"] = media.make_audio(result["data"]["turns"], lang, bar.progress)
        else:
            result["file"] = media.make_video(result["data"]["slides"], bar.progress)
    except Exception as error:
        st.error(str(error))
    bar.empty()


# ---------- Main area ----------
chat_tab, studio_tab = st.tabs(["💬 Chat", "🎛️ Studio"])

with chat_tab:
    history = st.container()
    with history:
        for message in state.chat:
            st.chat_message(message["role"]).markdown(message["content"])
    question = st.chat_input("Ask about your sources")
    if question:
        with history:
            st.chat_message("user").markdown(question)
            last = next((m["content"] for m in reversed(state.chat) if m["role"] == "user"), "")
            context, _ = src.build_context(state.sources, budget, f"{question} {last}")
            try:
                with st.spinner("Thinking..."):
                    answer = llm.chat(api_key, model, context, state.chat, question)
                st.chat_message("assistant").markdown(answer)
                state.chat += [{"role": "user", "content": question},
                               {"role": "assistant", "content": answer}]
            except llm.FriendlyError as error:
                st.error(str(error))

with studio_tab:
    features = ["Audio Overview", "Video Overview", "Mind Map", "Quiz", "Flashcards",
                *llm.TEXT_TASKS, "Data Table"]
    feature = st.selectbox("What do you want to create?", features)
    focus = st.text_input("Focus on a topic (optional)")
    n = 8
    if feature == "Quiz":
        n = st.slider("Number of questions", 3, 12, 8)
    elif feature == "Audio Overview":
        n = st.slider("Length (conversation turns)", 6, 24, 12)

    # video slides use an English-only font
    lang = "English" if feature == "Video Overview" else language
    if feature == "Video Overview" and language != "English":
        st.caption("Video Overview is English only.")

    if st.button(f"Generate {feature}", type="primary"):
        context, _ = src.build_context(state.sources, budget, focus or None)
        try:
            with st.spinner("Writing... (may pause if Groq's rate limit is reached)"):
                data = llm.generate(api_key, model, feature, context, lang, n, focus)
            result = {"data": data, "language": lang}
            if feature in ("Audio Overview", "Video Overview"):
                add_media(feature, result, lang)
            state.version += 1
            result["version"] = state.version
            state.results[feature] = result
        except llm.FriendlyError as error:
            st.error(str(error))

    if feature in state.results:
        result = state.results[feature]
        st.divider()
        if feature in ("Audio Overview", "Video Overview") and "file" not in result:
            if st.button("Retry voice and media (no new Groq request)"):
                add_media(feature, result, result["language"])
        show(feature, result, result["version"])
