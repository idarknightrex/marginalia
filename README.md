# Marginalia

A local-first, privacy-first, multi-model research workbench.

Marginalia is a thinking tool for researchers — not an answer machine. It fires the same prompt against a council of models drawn from distinct training cultures and geographic provenances, producing a topology of responses the researcher can move inside rather than a negotiated middle ground to accept. The researcher remains the epistemological centre. The library is the intelligence.

**License:** MIT  
**Platform:** macOS (Apple Silicon), runs headless via launchd  
**Stack:** Flask · SQLite · Ollama · flat markdown canonical files

---

## Philosophy

Marginalia is margin notes. Not a CLI, not an answer machine, not a replacement for paper-based research — the digital equivalent of the annotation in the margin of a text, except the margin can respond, pressure-test, and connect across your whole library.

The paper-based research paradigm is the origin, not something being replaced. Marginalia extends it into a space where the margin has memory, annotations connect to each other, and a council of models with genuinely different epistemic provenances can read what you've written in other margins. The boulder rolls through the same territory the pen traced.

A single model is an answer machine. Two models provide a balance. Three or more models is a topology — a space of ideas the researcher can move inside, pull against, and mark with the trace of their own judgment. If you don't end a work window with a few dangling threads, something is missing. Productive incompletion is the point, not a failure state.

Intentional friction in the UI (manual slugs, hand-cycled status, Save & Break as deliberate gesture) is epistemological commitment made visible.

---

## Infrastructure

- **Server:** any machine that can run Ollama; a 16 GB Apple Silicon Mac runs the local council one model at a time
- **Local models via Ollama:** DeepSeek R1, Qwen 2.5, Mistral, Gemma 4, Llama 3.1, Command R7B
- **Cloud (optional):** Gemini, Anthropic, OpenAI
- **Your data:** flat markdown files in `canonical/`, readable without the tool, never part of this repo

---

## Setup

### Prerequisites
```bash
pip3 install -r requirements.txt
```

Ollama must be installed and running. Pull the council models:
```bash
ollama pull deepseek-r1:8b
ollama pull qwen2.5:14b
ollama pull mistral:7b
ollama pull gemma4:latest
ollama pull llama3.1:8b
ollama pull command-r7b:latest
```

### Configuration
Copy `.env.example` to `setup.env` and fill in API keys. At minimum, the tool runs fully local with no API keys — cloud models simply won't activate.

### Running
```bash
python3 app.py
```

Or via launchd for headless autostart; GETTING-STARTED.md has an example.

---

## Support

Ko-fi: `ko-fi.com/llmarginalia`  
