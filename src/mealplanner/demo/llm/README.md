Canned model answers for demo mode: one `<OutputModelClassName>.json` per output model.

`OptionBatch.json` holds two lunches and two dinners, each tagged `lunch` or `dinner`. The
wired-mode stub CLI (`agentbrowser.stub_cli`) answers a slate call from it: it keeps the options
tagged with the meal type the prompt asks for and returns as many as the schema requires, so ask
for two lunches and two dinners. `DemoLLMClient` returns the file as is, so it validates only for
a batch of exactly four options.

`NoteTags.json` is the answer to summarizing any note: `likes cuisine: teriyaki` and
`likes ingredient: chicken`. Every note in demo mode gets these two key points.
