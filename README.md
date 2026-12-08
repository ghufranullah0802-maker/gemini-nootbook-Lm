# Study Notebook

A NotebookLM-style study app made with Streamlit and Groq.

**Features:** chat with citations, Audio Overview, Video Overview, Mind Map, Quiz,
Flashcards, Summary, Briefing Doc, Study Guide, FAQ, Timeline, Data Table, slide deck.

**Sources:** PDF, DOCX, TXT, MD, website link, YouTube link, pasted text.

## Deploy
1. Create a free key at https://console.groq.com/keys
2. On GitHub create a new repository and upload all these files (Add file > Upload files).
3. Open https://share.streamlit.io, sign in with GitHub, choose **Create app**,
   pick the repository, and set the main file to `app.py`.
4. In **Advanced settings > Secrets** add:

       GROQ_API_KEY = "your_key_here"

5. Press **Deploy**.

Never put the key inside a file on GitHub. If the app is public, visitors use your
Groq quota. To avoid that, leave the secret out; each user then types their own key.

## Run on a computer
    pip install -r requirements.txt
    streamlit run app.py

## Limits
- Groq's free plan is small, so long documents are sampled, not read in full.
- Voices come from free services (edge-tts, then gTTS) that can sometimes fail.
- YouTube often blocks cloud servers; paste the transcript if a link fails.
- Video is a narrated slideshow in English. Scanned PDFs are not supported.
- AI output can be wrong. Check important facts against your source.
