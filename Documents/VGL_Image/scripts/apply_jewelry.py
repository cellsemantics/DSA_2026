import argparse
import base64
import json
import os
import tempfile

from openai import OpenAI
from PIL import Image, UnidentifiedImageError

try:  # Optional AVIF support if installed
    import pillow_avif  # type: ignore  # noqa: F401
except ImportError:
    try:
        import pillow_avif_plugin  # type: ignore  # noqa: F401
    except ImportError:
        pass


def load_config(config_path: str) -> dict:
    with open(config_path, "r", encoding="utf-8") as config_file:
        return json.load(config_file)


def sanitize_prompt(text: str) -> str:
    replacements = {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "-",
    }
    for src, dest in replacements.items():
        text = text.replace(src, dest)
    return text


def build_prompt(config: dict, model_path: str, jewelry_path: str) -> str:
    template = config.get("prompt_template") or config.get("prompt")
    if not template:
        raise ValueError("Config must include 'prompt_template' or 'prompt'.")

    prompt_vars = {
        "jewelry_description": config.get("jewelry_description", "jewelry piece"),
        "model_filename": os.path.basename(model_path),
        "jewelry_filename": os.path.basename(jewelry_path),
    }
    return sanitize_prompt(template.format_map(prompt_vars))


def resize_to_match(model_path: str, jewelry_path: str) -> str:
    try:
        model_img = Image.open(model_path)
        jewelry_img = Image.open(jewelry_path)
    except UnidentifiedImageError as exc:
        raise ValueError(
            "Could not read one of the images. Please use PNG or JPG, "
            "or install pillow-avif-plugin for AVIF support."
        ) from exc

    with model_img, jewelry_img:
        target_size = model_img.size
        resized = jewelry_img.convert("RGBA").resize(target_size, Image.LANCZOS)

        tmp_file = tempfile.NamedTemporaryFile(
            suffix=".png", delete=False, prefix="jewelry_resized_"
        )
        tmp_path = tmp_file.name
        tmp_file.close()
        resized.save(tmp_path, format="PNG")
        return tmp_path


def ensure_parent_dir(path: str) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent, exist_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Resize a jewelry image to match a model image and apply it via OpenAI image edit."
    )
    parser.add_argument("--model-image", required=True, help="Path to the model image.")
    parser.add_argument("--jewelry-image", required=True, help="Path to the jewelry image.")
    parser.add_argument("--config", required=True, help="Path to JSON config.")
    parser.add_argument("--output", help="Optional output path override.")
    args = parser.parse_args()

    if not os.path.isfile(args.model_image):
        raise FileNotFoundError(f"Model image not found: {args.model_image}")
    if not os.path.isfile(args.jewelry_image):
        raise FileNotFoundError(f"Jewelry image not found: {args.jewelry_image}")
    if not os.path.isfile(args.config):
        raise FileNotFoundError(f"Config not found: {args.config}")

    if not os.environ.get("OPENAI_API_KEY"):
        raise EnvironmentError("OPENAI_API_KEY environment variable is not set.")

    config = load_config(args.config)
    prompt = build_prompt(config, args.model_image, args.jewelry_image)

    resized_path = resize_to_match(args.model_image, args.jewelry_image)
    output_path = args.output or config.get("output_path", "jewelry_edit_output.png")
    ensure_parent_dir(output_path)

    try:
        client = OpenAI()
        with open(args.model_image, "rb") as model_file, open(
            resized_path, "rb"
        ) as jewelry_file:
            result = client.images.edit(
                model=config.get("model", "gpt-image-1"),
                image=[model_file, jewelry_file],
                prompt=prompt,
                input_fidelity=config.get("input_fidelity", "high"),
            )

        image_base64 = result.data[0].b64_json
        image_bytes = base64.b64decode(image_base64)
        with open(output_path, "wb") as output_file:
            output_file.write(image_bytes)
    finally:
        if os.path.isfile(resized_path):
            os.remove(resized_path)

    print(f"Saved output to {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
