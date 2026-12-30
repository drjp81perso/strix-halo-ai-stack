# AIStation Image Router 0.1.1

Admin-only preview for Open WebUI 0.14.3 and ComfyUI 0.50.0. Not a global filter. No deployment is automatic.

## Start with the Pipe

1. Review `integrations/owui/image_pipe.py`. Create an Open WebUI Pipe Function with ID `aistation_image` and paste the source. Enable it for a private administrator test. Keep the native image feature and tools off in that chat. The host must provide Python 3.11+, HTTPX, Pillow and Pydantic 2. No shared directories or shell access.
2. Set `base_url` to the trusted ComfyUI root (no /api). This preview supports an endpoint without HTTP authentication only. Use an isolated trusted network. Do not embed credentials. Confirm access from the WebUI container, not just the terminal. The Pipe makes direct HTTP calls, without proxy environment or redirects.
3. Leave `mode=commands`, `seed_mode=fixed`, seed 42 and `validation=reject_black`. Set `enabled=true`. Select the Pipe as the chat model. `operations` restricts permitted operations. With `automatic`, every turn on this dedicated model requests an image based on attachment count; it does not classify questions. Use commands if a referenced image could be missing.
4. Use new image attachments in the current message only. No implicit previous image. If WebUI does not supply ordered inline image parts, stop and check the client. The Pipe rejects unresolved URLs, file-count mismatches and excess attachments. It uses PNG/JPEG/WebP still images, 16 MP and 16 MiB each, RGB without metadata or masks. The response is Markdown with inline PNG. Verify rendering and persistence on a private chat. ComfyUI can retain uploads, prompts and saved outputs. WebUI can retain chat data.

## Pilot checklist

Use synthetic images. Confirm exactly one job per deliberate request in ComfyUI history.

| Request | Check |
|---|---|
| `/generate a blue cube` | No loaders. New 1024 square image. |
| `/combine put the pattern from image 2 onto image 1` | Two distinct names in order, Boolean true. |
| `/edit make the cube green` with a new source | Same new name in both loaders, Boolean false. No previous reference. |
| `/edit` without an image or three inputs | Reject before upload. |
| Black result | Report instead of returning a blank image. |

Generation uses a derived Klein 4B graph, not the separate 9B template. Edit uses Super Edit with 76.image, 128.image, 92:126.value, 92:109.text, 92:106.noise_seed, output 94. Edit and generation JSON are embedded defaults. Only trusted admins may replace them with API exports and matching node addresses. Do not paste UI workflow JSON. Templates must have one SaveImage and compatible node types. No model override. Both default graphs use four steps. The Function rebuilds each request. Fixed seeds are not duplicate suppression. No retry or cancellation: check history before resubmitting after timeout.

## Optional command Filter

Only after the Pipe passes: create a separate private Filter from `integrations/owui/image_filter.py`. Confirm its `pipe_id`, then select `commands` and scope to one local test model. Never attach globally. Test ordinary vision questions (no job), then explicit commands (exactly one). Test that the original chat provider does not receive a routed command. Inlet dispatch and slash handling depend on the installed client and other filters. If the client consumes slash commands use the dedicated automatic Pipe. Disable the Filter before disabling the Pipe to roll back. No native connection changes are necessary.

## Verification

From the repository root run `python -B -m unittest discover -s integrations/owui -v` and `ruff check integrations/owui`. Tests use synthetic images and mocked HTTP. They do not certify live rendering, backend inference, transport from WebUI, or request deduplication.

Version references: [middleware](https://github.com/open-webui/open-webui/blob/v0.14.3/backend/open_webui/utils/middleware.py), [dispatch](https://github.com/open-webui/open-webui/blob/v0.14.3/backend/open_webui/utils/chat.py), [Pipe hooks](https://github.com/open-webui/open-webui/blob/v0.14.3/backend/open_webui/functions.py), [Valve UI](https://github.com/open-webui/open-webui/blob/v0.14.3/src/lib/components/common/Valves.svelte).

## Low-contrast guard

Select `reject_flat` to withhold black and nearly uniform results. It rejects outputs when all three channel standard deviations are below 5 on the 0 to 255 scale. This heuristic can reject intentional low-contrast art. It cannot detect all bad outputs. It does not change ComfyUI files or retry a job.
