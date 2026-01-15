import base64
import os
import tempfile
from pathlib import Path

from flask import Flask, jsonify, render_template, request
from openai import OpenAI

from scripts.apply_jewelry import (
    build_prompt,
    ensure_parent_dir,
    load_config,
    resize_to_match,
    sanitize_prompt,
)

APP_DIR = Path(__file__).resolve().parent
ROOT_DIR = APP_DIR.parent
DEFAULT_CONFIG = ROOT_DIR / "config" / "jewelry_edit.json"

app = Flask(
    __name__,
    template_folder=str(APP_DIR / "templates"),
    static_folder=str(APP_DIR / "static"),
)
app.config["TEMPLATES_AUTO_RELOAD"] = True
app.jinja_env.auto_reload = True


def require_api_key(api_key: str | None) -> None:
    if api_key:
        return
    if not os.environ.get("OPENAI_API_KEY"):
        raise EnvironmentError("OPENAI_API_KEY environment variable is not set.")


def save_upload(file_storage) -> str:
    suffix = Path(file_storage.filename).suffix or ".png"
    tmp_file = tempfile.NamedTemporaryFile(delete=False, suffix=suffix, prefix="upload_")
    tmp_path = tmp_file.name
    tmp_file.close()
    file_storage.save(tmp_path)
    return tmp_path


def safe_output_name(name: str) -> str:
    cleaned = name.strip().replace("/", "").replace("\\", "")
    if not cleaned:
        return "jewelry_edit_output.png"
    if "." not in cleaned:
        cleaned += ".png"
    return cleaned


@app.route("/", methods=["GET"])
def index():
    config = load_config(str(DEFAULT_CONFIG))
    return render_template(
        "index.html",
        prompt_template=config.get("prompt_template", ""),
    )


@app.route("/api/edit", methods=["POST"])
def edit_image():
    model_file = request.files.get("model_image")
    jewelry_file = request.files.get("jewelry_image")
    jewelry_description = request.form.get("jewelry_description", "").strip()
    prompt_override = request.form.get("prompt_override", "").strip()
    output_name = request.form.get("output_name", "jewelry_edit_output.png").strip()
    api_key = request.form.get("api_key", "").strip()

    try:
        require_api_key(api_key)
    except EnvironmentError as exc:
        return jsonify({"error": str(exc)}), 400

    if not model_file or not jewelry_file:
        return jsonify({"error": "Both model_image and jewelry_image are required."}), 400

    config = load_config(str(DEFAULT_CONFIG))
    if jewelry_description:
        config["jewelry_description"] = jewelry_description

    model_path = save_upload(model_file)
    jewelry_path = save_upload(jewelry_file)
    resized_path = None

    try:
        resized_path = resize_to_match(model_path, jewelry_path)
        prompt = prompt_override or build_prompt(config, model_path, jewelry_path)
        prompt = sanitize_prompt(prompt)

        client = OpenAI(api_key=api_key or None)
        with open(model_path, "rb") as model_fp, open(resized_path, "rb") as jewelry_fp:
            result = client.images.edit(
                model=config.get("model", "gpt-image-1"),
                image=[model_fp, jewelry_fp],
                prompt=prompt,
                input_fidelity=config.get("input_fidelity", "high"),
            )

        image_base64 = result.data[0].b64_json
        image_bytes = base64.b64decode(image_base64)

        output_dir = ROOT_DIR / "outputs"
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = output_dir / safe_output_name(output_name)
        with open(output_path, "wb") as output_file:
            output_file.write(image_bytes)

        return jsonify(
            {
                "output_name": output_path.name,
                "output_path": str(output_path),
                "image_base64": image_base64,
            }
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500
    finally:
        for path in [model_path, jewelry_path, resized_path]:
            if path and os.path.isfile(path):
                os.remove(path)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
