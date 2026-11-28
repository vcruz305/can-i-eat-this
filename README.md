# Can I Eat This?

![Can I Eat This? checking a full breakfast for three people, one step at a time](docs/screenshot-checking.png)

Snap a photo of a meal and get an answer for **your** health, not a calorie count.

You add the people eating (their conditions, medicines, allergies and intolerances), take or upload a photo, and a vision language model checks the plate for each of them:

- **Yes**, **With changes** or **Better not**, per person
- every concern tied to a specific food on the plate, with the reason and a concrete swap ("Try: grilled mushrooms instead")
- what on the plate works well for them
- the foods it sees, with portions, confidence and estimated nutrients (carbs, sugar, fibre, protein, fat, sodium, potassium)

The same plate gets different answers for different people. In the screenshot above, a full English breakfast is "with changes" for a 79-year-old with diabetes and kidney disease on lisinopril (potassium in the black pudding, salt, starch), and "with changes" for a pregnant woman for a different reason: the runny fried eggs are a food-safety risk, so cook them firm.

**Medical first.** The model is told to check things a calorie counter ignores:

- condition rules: diabetes, kidney disease (potassium, phosphorus, sodium), high blood pressure, heart failure, gout, celiac (including hidden gluten), lactose intolerance, IBS, high cholesterol, pregnancy (listeria, raw fish, high-mercury fish), cancer treatment or a weak immune system (raw or undercooked food)
- medicine and food interactions: warfarin and vitamin K, statins and grapefruit, MAOIs and tyramine (aged cheese, cured meat, soy sauce), ACE inhibitors and potassium, levothyroxine timing, metformin and alcohol, lithium and salt, some antibiotics and dairy
- allergies: it flags an allergen when it's present **or can't be ruled out** from a photo, and never calls a food allergen-free

This is a demo of what a model can do, **not medical advice**. A photo can't show hidden ingredients, cross-contamination or how food was cooked. With allergies, always check the ingredients.

## Demo video

[`docs/demo.mp4`](docs/demo.mp4) (1920×1080, 1 min 41 s): one sushi platter checked for three synthetic people with **Ling Sante 3.1 Air VL** (5.12 bpw quant) running locally on one DGX Spark, app and model on the same machine.

- **Ernesto**, 79 (type 2 diabetes, kidney disease, lisinopril, warfarin): *With changes*. Skip the roe (sodium, potassium, phosphorus), halve the rice, go light on soy sauce.
- **Sam**, 36 (high cholesterol on atorvastatin, lactose intolerant): *Yes*. Plenty of fish for his cholesterol goal, and no dairy.
- **Dana**, 52 (chemotherapy, celiac, shellfish allergy): *Better not*. Raw fish with a low white-cell count, shrimp and the molluscs for her shellfish allergy, possible gluten in the fried roll.

Real run: 6 min 59 s for all four steps, 12,624 tokens in, 19,920 out (mostly reasoning), 47.4 tokens per second. In the video the thinking is shown 7× faster and the writing 2× faster, with a caption saying so; the page's own clocks show the real time.

![Result for three people](docs/screenshot-result.png)

## How it checks, step by step

1. **Reading the plate.** The model looks at the photo and lists the foods, portions and nutrients. Its thinking shows live in a preview box under the photo.
2. **One person at a time.** The model then judges the plate against each person's health profile. Their card shows the model's thinking live while it works, then the verdict, flags and swaps. Everyone else waits with "Up next".

When a step is done, "How it reasoned" keeps the model's full reasoning for that step.

The check runs on the server, not in the page. If you lock your phone or switch apps, it keeps going, and the page catches up when you come back (even after a reload).

**Fix what it got wrong.** Tap any food name to correct it ("brown rice", not "white rice"), then press *Re-check with my corrections*. The re-check skips the photo step and judges your corrected list.

## Recommended models

Any OpenAI-compatible **vision** model works (see [Use another model](#use-another-model)). The recommended model is **Ling Sante 3.1 Air VL**, the vision-language model in inclusionAI's Ling Sante 3.1 medical family:

| Model | Original weights | Quantized for one machine (REXL3, by vcruz305) |
|---|---|---|
| **Ling Sante 3.1 Air VL** (recommended) | [inclusionAI/LingSante-3.1-air-VL](https://huggingface.co/inclusionAI/LingSante-3.1-air-VL) | [vcruz305/LingSante-3.1-Air-VL-REXL3-SAGE-5.12bpw](https://huggingface.co/vcruz305/LingSante-3.1-Air-VL-REXL3-SAGE-5.12bpw): 5.12 bpw, about 74 GiB, fits one 96 GB GPU or a 128 GB unified-memory machine |

The screenshots in this repo come from that 5.12 bpw quant, running locally on one DGX Spark at about 47 tokens per second. A three-person check takes about 7–8 minutes there, most of it the model thinking.

## Quick start

Needs only Python 3 (no packages to install).

```bash
git clone https://github.com/vcruz305/can-i-eat-this
cd can-i-eat-this
LING_BASE_URL=http://127.0.0.1:8000/v1 LING_MODEL=lingsante-3.1-air-vl python3 app/server.py
```

Open http://127.0.0.1:8777. Four synthetic sample people are loaded the first time (three selected); edit them, remove them or add your own. Profiles stay in your browser.

On a phone, "Take photo" opens the camera. To reach the app from your phone, run it behind something like Tailscale or a reverse proxy with HTTPS (phones only allow the camera on HTTPS pages).

### Server settings (environment variables)

| Variable | Default | What it does |
|---|---|---|
| `LING_BASE_URL` (or `OPENAI_BASE_URL`) | none | OpenAI-compatible base URL, e.g. `http://127.0.0.1:8000/v1` |
| `LING_API_KEY` (or `OPENAI_API_KEY`) | none | API key, if the endpoint needs one |
| `LING_MODEL` (or `OPENAI_MODEL`) | `lingsante-3.1-air-vl` | Model ID |
| `HW_LABEL` | none | Text under the model name in the header, e.g. `Running locally on my GPU` |
| `PORT` | `8777` | Port (the server only listens on 127.0.0.1) |
| `MAX_TOKENS` | `16000` | Max tokens per step (reasoning plus answer) |
| `MAX_PARALLEL` | `1` | Model calls at once; other checks wait in line and see their place |
| `ALLOW_CLIENT_ENDPOINT` | `1` | Set to `0` on a shared server so visitors can't point it at another endpoint |

## Use another model

Click the model badge in the top-right corner. Enter a base URL, an API key if needed, and a model ID (or press *Load models*). There are presets for vLLM / SGLang, Ollama, LM Studio, llama.cpp and OpenRouter. Settings are saved in your browser; *Use server default* clears them.

The model must accept images in the OpenAI chat format (`image_url` content parts). Reasoning models are supported whether they stream `reasoning_content` or put their thinking in `<think>` tags.

Calls go through the app's own server, so there are no browser CORS problems, and an API key entered in the page is only sent to that server.

## What's in the repo

```
app/
  index.html     the whole UI (no build step)
  server.py      serves the UI and runs each check as a background job (Python standard library only)
  people.json    four synthetic sample profiles
  samples/       two openly licensed sample photos (see samples/CREDITS.md)
  fonts/         Fraunces, Instrument Sans, JetBrains Mono (SIL Open Font License)
tools/
  fake_openai.py a fake OpenAI-compatible vision server for testing without a model
  qa_steps.py    browser test: step order, live thinking per person, resume after a reload, re-check, phone layout
  try_people.py  runs one real check without a browser and prints the verdicts
  e2e.py         runs a sample plate through a real model in a browser and saves screenshots
  rec_plate.py   records a 1920×1080 demo (raw video + step timings)
  edit_plate.py  cuts the recording: real time for setup and results, captioned speed-ups for thinking
fixtures/        a real Ling Sante 3.1 Air VL answer for the sushi sample, used by the fake server
docs/            demo video and screenshots
```

Run the tests (needs `pip install playwright` and Chrome):

```bash
SLOW=4 python3 tools/fake_openai.py 8791 &
LING_BASE_URL=http://127.0.0.1:8791/v1 PORT=8792 python3 app/server.py &
python3 tools/qa_steps.py http://127.0.0.1:8792/ /tmp/qa
```

### API

- `POST /api/check` with `{"people": [...], "image": "data:image/jpeg;base64,..."}` (or `"foods": [...]` to re-check a corrected list) returns `{"job": id}`.
- `GET /api/job/<id>?from=N` streams the job's events (server-sent events) from number N: `step`, `reasoning`, `content`, `result`, `usage`, `done`, `error`. Reconnect with the last number plus one to resume.

## Privacy

Profiles and the endpoint settings stay in your browser's local storage. Photos and profiles are sent to the app's server and from there to the model endpoint you choose. With a local model nothing goes to a third party. The server keeps a finished check in memory for three hours so a page can resume it, and writes nothing to disk.

## License

Code: MIT, see [LICENSE](LICENSE). Sample photos keep their own licenses, see [app/samples/CREDITS.md](app/samples/CREDITS.md). Fonts: SIL Open Font License.
