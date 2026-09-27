"""Validate the versioned Eval Dataset without invoking Runtime or an LLM."""
from app.evals.dataset import load_dataset


def main() -> int:
    dataset = load_dataset()
    print(
        f"Eval Dataset {dataset.manifest.version}: "
        f"{len(dataset.cases)} cases, {len(dataset.fixtures)} fixtures; data validation passed."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
