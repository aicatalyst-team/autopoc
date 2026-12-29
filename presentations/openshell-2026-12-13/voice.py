import json
import os
from pathlib import Path

from autopoc.executive_speech import LEXICON, _HeartEngine, _write_wav, verify_speech_assets

root = Path(os.environ["AUTOPOC_SPEECH_ASSETS"])
engine = _HeartEngine(root, verify_speech_assets(root))
for key, _, __, speech in json.loads(Path("scenes.json").read_text()):
    text = (
        speech.replace("Q & A", "questions and answers")
        .replace("“", "")
        .replace("”", "")
        .replace("’", "'")
    )
    chunk = engine.synthesize(LEXICON.apply(text))
    _write_wav(Path("voice") / (key + ".wav"), chunk.pcm16)
    print(key, round(len(chunk.pcm16) / 48000, 2), flush=True)
