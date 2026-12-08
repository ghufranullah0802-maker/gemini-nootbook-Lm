"""Audio overview, video overview, slide deck and mind map."""
import asyncio
import io
import subprocess
import tempfile
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont

VOICES = {
    "English": {"A": "en-US-AndrewNeural", "B": "en-US-AvaNeural"},
    "Urdu": {"A": "ur-PK-AsadNeural", "B": "ur-PK-UzmaNeural"},
}


def speak(text, path, language="English", speaker="A"):
    """Save speech as MP3. Tries edge-tts first, then Google TTS."""
    try:
        import edge_tts

        async def run():
            await edge_tts.Communicate(text, VOICES[language][speaker]).save(str(path))

        asyncio.run(asyncio.wait_for(run(), 40))
        if Path(path).stat().st_size > 0:
            return
    except Exception:
        pass
    try:
        from gtts import gTTS
        if language == "Urdu":
            gTTS(text, lang="ur").save(str(path))
        else:
            gTTS(text, lang="en", tld="com" if speaker == "A" else "co.uk").save(str(path))
    except Exception as error:
        raise RuntimeError(f"Both free voice services failed. Try again later. ({error})")


def ffmpeg(*args):
    command = [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", *map(str, args)]
    done = subprocess.run(command, capture_output=True, text=True, timeout=300)
    if done.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {done.stderr[-400:]}")


def join(parts, folder, output, codec):
    listing = Path(folder) / "list.txt"
    listing.write_text("".join(f"file '{Path(p).name}'\n" for p in parts))
    ffmpeg("-f", "concat", "-safe", "0", "-i", listing, *codec, output)


def make_audio(turns, language="English", progress=None):
    with tempfile.TemporaryDirectory() as folder:
        parts = []
        for i, turn in enumerate(turns):
            path = Path(folder) / f"{i:03}.mp3"
            speak(turn["text"], path, language, turn["speaker"])
            parts.append(path)
            if progress:
                progress((i + 1) / len(turns))
        output = Path(folder) / "overview.mp3"
        # re-encode: the two voice services use different audio settings
        join(parts, folder, output, ["-c:a", "libmp3lame", "-ar", "24000", "-ac", "1", "-b:a", "64k"])
        return output.read_bytes()


def wrap(draw, text, font, width):
    lines, line = [], ""
    for word in text.split():
        while draw.textlength(word, font=font) > width:  # very long word
            cut = len(word) - 1
            while cut > 1 and draw.textlength(word[:cut], font=font) > width:
                cut -= 1
            if line:
                lines.append(line)
                line = ""
            lines.append(word[:cut])
            word = word[cut:]
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=font) <= width:
            line = trial
        else:
            lines.append(line)
            line = word
    return lines + ([line] if line else [])


def slide_image(slide, number, total):
    image = Image.new("RGB", (1280, 720), "#101828")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 18, 720), fill="#7c9cff")
    # shrink the text until everything fits on the slide
    for scale in (1.0, 0.85, 0.72, 0.6, 0.5):
        title_font = ImageFont.load_default(size=int(56 * scale))
        body_font = ImageFont.load_default(size=int(36 * scale))
        title = wrap(draw, slide["title"], title_font, 1120)
        bullets = [wrap(draw, b, body_font, 1070) for b in slide["bullets"]]
        height = len(title) * 70 * scale + 40 + sum(len(b) * 48 * scale + 22 for b in bullets)
        if height <= 560:
            break
    y = 70
    for line in title:
        draw.text((80, y), line, font=title_font, fill="white")
        y += int(70 * scale)
    y += 40
    for bullet in bullets:
        size = int(36 * scale)
        draw.ellipse((84, y + size // 2 - 5, 96, y + size // 2 + 7), fill="#7c9cff")
        for line in bullet:
            draw.text((120, y), line, font=body_font, fill="#d0d5dd")
            y += int(48 * scale)
        y += 22
    draw.text((1170, 665), f"{number}/{total}", font=ImageFont.load_default(size=24), fill="#667085")
    return image


def make_video(slides, progress=None):
    """One image + one narration per slide, joined into an MP4."""
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        parts = []
        for i, slide in enumerate(slides):
            png, mp3, mp4 = folder / f"{i}.png", folder / f"{i}.mp3", folder / f"{i}.mp4"
            slide_image(slide, i + 1, len(slides)).save(png)
            speak(slide["narration"] or slide["title"], mp3)
            ffmpeg("-loop", "1", "-framerate", "10", "-i", png, "-i", mp3,
                   "-c:v", "libx264", "-preset", "veryfast", "-tune", "stillimage",
                   "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "44100", "-ac", "1", "-shortest", mp4)
            parts.append(mp4)
            if progress:
                progress((i + 1) / len(slides))
        output = folder / "overview.mp4"
        join(parts, folder, output, ["-c", "copy", "-movflags", "+faststart"])
        return output.read_bytes()


def make_pptx(slides):
    from pptx import Presentation
    deck = Presentation()
    for slide in slides:
        page = deck.slides.add_slide(deck.slide_layouts[1])
        page.shapes.title.text = slide["title"]
        page.placeholders[1].text = "\n".join(slide["bullets"])
        page.notes_slide.notes_text_frame.text = slide["narration"]
    buffer = io.BytesIO()
    deck.save(buffer)
    return buffer.getvalue()


def mind_map_dot(data):
    def label(text):
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'

    lines = ["digraph G {", 'rankdir=LR; node [shape=box, style="rounded,filled", fontname="Arial"];',
             f'root [label={label(data["title"])}, fillcolor="#7c9cff"];']
    for i, branch in enumerate(data["branches"]):
        lines.append(f'b{i} [label={label(branch["name"])}, fillcolor="#c7d4ff"]; root -> b{i};')
        for j, child in enumerate(branch["children"]):
            lines.append(f'b{i}c{j} [label={label(child)}, fillcolor="#eef2ff"]; b{i} -> b{i}c{j};')
    return "\n".join(lines + ["}"])
