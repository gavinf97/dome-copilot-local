# Connect a model

DOME Copilot drafts answers with a model that you choose: a cloud service with your own key, a model on your own computer, or any address that speaks the OpenAI chat completions API.

## Choose a model

| You have | Use | You need |
| --- | --- | --- |
| A key for a cloud service | its entry in the list below | the key and a model name |
| A computer with memory to spare | Ollama or LM Studio | a model that fits in its free memory |
| A model server at work or on your network | Other address | its address, and a key if it asks for one |

Copilot sends the paper only to the address you choose. A cloud service sees the text of the paper. A local model keeps it on your computer.

## A cloud service with your own key

1. Make a key on the service's key page. The table at the end links to each one.
2. In Copilot, choose the service, paste the key and press Test connection.
3. Choose a model from the list, or type its name if the service has no list.

Copilot keeps the key in your system keyring: Keychain on macOS, Credential Manager on Windows, and the Secret Service (GNOME Keyring or KWallet) on Linux. It never writes the key to a log.

Without a keyring, set the key in an environment variable or in a `.env` file in the folder where you start Copilot. The name is `DOME_COPILOT_KEY_` and the service id in capitals:

```
DOME_COPILOT_KEY_OPENAI=sk-...
DOME_COPILOT_KEY_HUGGINGFACE=hf_...
```

A key in the keyring is used first, then the environment, then `.env`. Keep `.env` out of git.

Azure OpenAI needs the name of your resource, and the model name is the name of your deployment. Amazon Bedrock needs the region, such as `eu-west-1`, and a Bedrock API key. Copilot cannot sign requests with AWS access keys (SigV4), so Bedrock works only through its OpenAI-compatible address with an API key.

## A model on your own computer with Ollama

1. Install Ollama from [ollama.com/download](https://ollama.com/download) and start it. On Linux, run `ollama serve` if the service is not running already.
2. Download a model in a terminal, for example:

   ```
   ollama pull gemma4
   ```

   A model needs about as much free memory as its download size, and more for a long paper, so check the size on its page at ollama.com first.
3. In Copilot, choose Ollama. The address is `http://localhost:11434`, and Copilot lists the models you have pulled.
4. Press Test connection. It loads the model, which can take a minute the first time, and shows how much context the model can take.

### The context size

The context is how much text the model can read at once, counted in tokens. A paper of 60,000 characters is about 20,000 tokens, and Copilot adds its questions and room for the answer.

Ollama starts most models with 4,096 tokens on a computer with less than 24 GB of graphics memory, which is too small for a paper. Copilot sets the context for each paper itself, through the native Ollama API, up to the most the model can take. You do not need to change `OLLAMA_CONTEXT_LENGTH`.

A larger context uses more memory. If Ollama says it ran out of memory, choose a smaller model, close other programs, or set a lower context limit in the model settings. Copilot also tells Ollama not to drop the start of a long prompt, so a paper is never cut without a message.

Ollama's own OpenAI-compatible address, `http://localhost:11434/v1`, is in the list as Ollama, OpenAI-compatible address. Use it only if the Ollama entry does not work, because it cannot set the context size, so long papers may not fit. The page offers the Ollama entry first, and on the command line `--base-url http://localhost:11434` or `http://localhost:11434/v1` without `--provider` uses the Ollama entry too. Give `--provider ollama-v1` to use the OpenAI-compatible address.

When a service reports that the model read far fewer tokens than Copilot sent, the server cut the prompt to fit a small context window, and the answers would rest on part of the paper. Copilot then stops the run and says how many tokens were read and sent. Choose the Ollama entry in place of the OpenAI-compatible address, set a larger context in the server, or choose a model with a larger context.

### Model size

- A model of 1B parameters, such as `gemma3:1b`, can only test the connection. On a real paper it copied the example from the prompt into every field.
- For drafts, try a model of 3B parameters or more, with a context of at least 16,000 tokens.
- A 7B model needs about 5 GB of free memory, and more for a long paper.

When no answer has a quote that was found in the paper, Copilot warns that the draft is of no use, and `dome-copilot run` exits with code 6.

## LM Studio

1. In LM Studio, download a model and load it. Set the context length in the load settings, for example 32768.
2. Open the Developer tab and start the server. The address is `http://localhost:1234/v1`.
3. In Copilot, choose LM Studio and press Test connection. Leave the key empty unless you turned on authentication in LM Studio.

LM Studio follows a JSON schema with most models, though its documents say models under 7 billion parameters may not.

## llama.cpp, vLLM and Jan

- llama.cpp server: start `llama-server` with `--alias` to give the model a short name and `-c` for the context size. Its documents give port 9931, and older builds used 8080, so change the address to match.
- vLLM: `vllm serve` listens on `http://localhost:8000/v1`. The key is the one you gave with `--api-key`, if any.
- Jan: turn on the local API server in Jan's settings. It listens on `http://localhost:1337/v1`.

Set the context size in the server itself. Copilot cannot change it for these servers.

## Any other address

Choose Other address and type the address that comes before `/chat/completions`, for example `https://llm.example.org/v1`. An address on the internet must use https. Plain http works only for this computer and private networks, such as `http://192.168.1.20:8000/v1`.

Copilot first asks for answers that follow a JSON schema. If the service refuses, it asks for plain JSON, and then for no JSON setting at all, and remembers what worked for the rest of the run.

## Test connection

Test connection sends one short question to the model and shows:

- whether the address answered
- whether the key was accepted
- which way of asking for JSON worked: a JSON schema, plain JSON, or none
- how much context the model can take, where the service says it
- which way of drafting suits your paper

On a paid service the test costs a few hundred tokens.

## Limits

- Small local models may give partial drafts, leave answers empty or put text where it does not belong. Check every answer against the paper before you accept it.
- When the model has room for the paper but not for one long answer, Copilot drafts one section at a time (the small model mode). That takes more calls, and each call still reads the whole paper.
- When the paper is longer than the model takes, Copilot reads it in passages (the short context mode), after the method of DOME Copilot v1. A first call writes a short card of the paper's own work, and each answer then gets the passages closest to its question, best first, as many as fit and up to 8. The passages are found by meaning with the service's embedding model where it has one, as AI4EOSC does, and otherwise by their words. Each answer sees only part of the paper, so check it with extra care.
- When not even a few passages fit, Copilot says how many tokens the paper needs, so choose a model with a longer context.
- Copilot shows a cost only for models whose prices it knows. For other models it shows the number of tokens, and your provider's bill is the record of what you spent.
- A model that answers without a JSON setting fails more often, because Copilot has to find the JSON in its text.

## Tested so far

These runs drafted one paper, PMC10716825 (MLcps, in GigaScience, 9 pages), on 3 December 2026, in the large model mode (then pipeline 2) and, for gemma3:1b, the small model mode (then pipeline 1) as well, on a laptop with 16 GB of memory and 4 GB of graphics memory. It is one paper, not a benchmark, so read the numbers as a rough guide.

| Provider | Model | Time | Cost | Fields answered | Quotes found | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| DeepSeek | deepseek-flash | 19 s | about 0.0045 US dollars | 14 of 21 | 11 of 12 | Three calls. The one quote not found left out words of the paper |
| Z.ai GLM | glm-5.3-flash | 356 s | not shown, as the app has no price for it | 19 of 21 | 19 of 19 | Closest to the published entry, but slow, with about 43,000 output tokens |
| Ollama | gemma3:1b | 57 to 86 s | none | 0 of 21 | 0 | Copied the example from the prompt into every field, even with a context of 32,768 tokens |
| Ollama | qwen2.5:3b | 677 s | none | 21 of 21 | 0 of 21 | Filled every field with template labels and made-up facts, such as 1.2M parameters. Partly on the processor of a laptop with 4 GB of graphics memory, at about 4 tokens a second. The run ended with exit code 6 |
| Ollama | qwen2.5:3b, small model mode | 703 s | none | 14 of 21 | 9 | Real quotes, but answers such as "Data Source Name: [Name]" copied the answer formats, and others were made up. Copilot now refuses an answer that holds such a placeholder |

"Fields answered" counts answers other than "Not enough information is available". "Quotes found" counts the quotes that Copilot found word for word in the paper, out of those the model gave. `dome-copilot validate entry.json --evidence evidence.json` gives both numbers for a run of your own.

## Services in the catalogue

Checked against each service's own documents on 2 December 2026. JSON is the first way Copilot asks: schema means a JSON schema, object means plain JSON, auto means Copilot starts with a schema and steps down when the service refuses it, and in the prompt means the schema is written into the question, because the service refuses every JSON setting. A service without a model list still works when you type the model name.

| Service | Address | Key | JSON | Model list |
| --- | --- | --- | --- | --- |
| Ollama | `http://localhost:11434` | none | auto, through `format` | yes |
| Ollama, OpenAI-compatible address | `http://localhost:11434/v1` | none | auto | yes |
| LM Studio | `http://localhost:1234/v1` | optional | auto | yes |
| llama.cpp server | `http://localhost:9931/v1` | optional | auto | yes |
| vLLM | `http://localhost:8000/v1` | optional | auto | yes |
| Jan | `http://localhost:1337/v1` | optional | auto | yes |
| OpenAI | `https://api.openai.com/v1` | [required](https://platform.openai.com/api-keys) | schema | yes |
| Anthropic | `https://api.anthropic.com/v1` | [required](https://platform.claude.com/settings/keys) | schema | yes |
| Google Gemini | `https://generativelanguage.googleapis.com/v1beta/openai` | [required](https://aistudio.google.com/apikey) | schema | yes |
| Mistral | `https://api.mistral.ai/v1` | [required](https://console.mistral.ai/api-keys) | object | yes |
| DeepSeek | `https://api.deepseek.com` | [required](https://platform.deepseek.com/api_keys) | object | yes |
| xAI Grok | `https://api.x.ai/v1` | [required](https://console.x.ai) | auto | yes |
| OpenRouter | `https://openrouter.ai/api/v1` | [required](https://openrouter.ai/settings/keys) | auto | yes |
| Groq | `https://api.groq.com/openai/v1` | [required](https://console.groq.com/keys) | auto | yes |
| Together AI | `https://api.together.ai/v1` | [required](https://api.together.ai/settings/api-keys) | auto | yes |
| Hugging Face | `https://router.huggingface.co/v1` | [required](https://huggingface.co/settings/tokens) | auto | yes |
| Fireworks AI | `https://api.fireworks.ai/inference/v1` | [required](https://app.fireworks.ai/settings/users/api-keys) | auto | yes |
| Cerebras | `https://api.cerebras.ai/v1` | [required](https://cloud.cerebras.ai) | auto | yes |
| NVIDIA | `https://integrate.api.nvidia.com/v1` | [required](https://build.nvidia.com/settings/api-keys) | auto | yes |
| Z.ai GLM | `https://api.z.ai/api/paas/v4` | [required](https://z.ai/manage-apikey/apikey-list) | object | no |
| Alibaba Qwen | `https://dashscope-intl.aliyuncs.com/compatible-mode/v1` | [required](https://modelstudio.console.alibabacloud.com) | auto | no |
| Moonshot Kimi | `https://api.moonshot.ai/v1` | [required](https://platform.moonshot.ai/console/api-keys) | auto | yes |
| MiniMax | `https://api.minimax.io/v1` | [required](https://platform.minimax.io/user-center/basic-information/interface-key) | auto | no |
| Cohere | `https://api.cohere.ai/compatibility/v1` | [required](https://dashboard.cohere.com/api-keys) | auto | no |
| Azure OpenAI | `https://{resource}.openai.azure.com/openai/v1` | [required](https://ai.azure.com) | schema | no |
| Amazon Bedrock | `https://bedrock-runtime.{region}.amazonaws.com/openai/v1` | Bedrock API key | auto | no |
| AI4EOSC | `https://vllm.cloud.ai4eosc.eu/v1` | [required](https://ai4eosc.eu) | in the prompt | yes |

Perplexity is not in the list, because its documents say Sonar chat completions ended on 27 September 2026. Alibaba now prefers an address for each workspace, such as `https://{WorkspaceId}.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1`, which you can type as an Other address.

The list lives in `src/dome_copilot/providers/providers.yml`. A service that is not there works as an Other address, and the `add-provider` skill explains how to add one.

## Sources

Each page was read on 2 December 2026.

Local servers:

- Ollama chat API: https://docs.ollama.com/api/chat
- Ollama API introduction and base addresses: https://docs.ollama.com/api/introduction
- Ollama model list: https://docs.ollama.com/api/tags
- Ollama running models: https://docs.ollama.com/api/ps.md
- Ollama show model, from its OpenAPI file: https://docs.ollama.com/openapi.yaml
- Ollama errors: https://docs.ollama.com/api/errors
- Ollama OpenAI compatibility: https://docs.ollama.com/api/openai-compatibility
- Ollama structured outputs: https://docs.ollama.com/capabilities/structured-outputs
- Ollama context length: https://docs.ollama.com/context-length
- Ollama source, for the truncate and shift fields and the done reasons: https://github.com/ollama/ollama/blob/main/api/types.go and https://github.com/ollama/ollama/blob/main/server/routes.go
- LM Studio OpenAI compatibility: https://lmstudio.ai/docs/developer/openai-compat
- LM Studio structured output: https://lmstudio.ai/docs/developer/openai-compat/structured-output
- LM Studio authentication: https://lmstudio.ai/docs/developer/core/authentication
- llama.cpp server: https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md
- vLLM OpenAI-compatible server: https://docs.vllm.ai/en/latest/serving/online_serving/openai_compatible_server/
- vLLM online serving: https://docs.vllm.ai/en/latest/serving/online_serving/
- vLLM structured outputs: https://docs.vllm.ai/en/latest/features/structured_outputs/
- Jan local API server: https://docs.jan.ai/desktop/api-server

Cloud services:

- OpenAI structured outputs: https://developers.openai.com/api/docs/guides/structured-outputs
- OpenAI model list: https://developers.openai.com/api/reference/resources/models/methods/list
- Anthropic structured outputs: https://platform.claude.com/docs/en/build-with-claude/structured-outputs
- Anthropic model list: https://platform.claude.com/docs/en/api/models/list
- Anthropic API versions: https://platform.claude.com/docs/en/api/versioning
- Google Gemini OpenAI compatibility: https://aistudio.google.com/docs/openai
- Mistral structured output: https://docs.mistral.ai/capabilities/structured_output/
- Mistral chat API: https://docs.mistral.ai/api/endpoint/chat
- Mistral API index: https://docs.mistral.ai/api/
- DeepSeek JSON output: https://api-docs.deepseek.com/guides/json_mode
- DeepSeek model list: https://api-docs.deepseek.com/api/list-models
- xAI structured outputs: https://docs.grok.com/docs/guides/structured-outputs
- xAI chat completions: https://docs.grok.com/developers/rest-api-reference/inference/chat-completions.md
- xAI model list: https://docs.grok.com/developers/rest-api-reference/inference/models.md
- xAI chat completions marked as deprecated: https://docs.grok.com/developers/model-capabilities/legacy/chat-completions.md
- xAI API reference: https://docs.grok.com/docs/api-reference
- OpenRouter structured outputs: https://openrouter.ai/docs/guides/features/structured-outputs
- OpenRouter model list: https://openrouter.ai/docs/api/api-reference/models/get-models
- Groq structured outputs: https://console.groq.com/docs/structured-outputs
- Together AI JSON mode: https://docs.together.ai/docs/json-mode
- Hugging Face Inference Providers: https://huggingface.co/docs/inference-providers/index
- Fireworks AI structured responses: https://docs.fireworks.ai/structured-responses/structured-response-formatting
- Cerebras structured outputs: https://inference-docs.cerebras.ai/capabilities/structured-outputs
- Cerebras OpenAI compatibility: https://inference-docs.cerebras.ai/resources/openai.md
- NVIDIA LLM APIs: https://docs.api.nvidia.com/nim/reference/llm-apis
- Z.ai chat completion: https://docs.z.ai/api-reference/llm/chat-completion
- Alibaba Model Studio JSON mode: https://www.alibabacloud.com/help/en/model-studio/json-mode
- Alibaba Model Studio OpenAI compatibility and regions: https://www.alibabacloud.com/help/en/model-studio/compatibility-of-openai-with-dashscope
- Moonshot Kimi chat API: https://platform.kimi.ai/docs/api/chat
- MiniMax OpenAI-compatible API: https://platform.minimax.io/docs/api-reference/text-openai-api
- Cohere compatibility API: https://docs.cohere.com/docs/compatibility-api
- Perplexity structured outputs: https://docs.perplexity.ai/guides/structured-outputs
- Perplexity chat completions and the end of Sonar chat completions: https://docs.perplexity.ai/api-reference/chat-completions-post
- Azure OpenAI v1 API: https://learn.microsoft.com/en-us/azure/ai-foundry/openai/api-version-lifecycle
- Amazon Bedrock chat completions: https://docs.aws.amazon.com/bedrock/latest/userguide/inference-chat-completions.html
