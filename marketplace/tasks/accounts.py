import logging

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task(
    bind=True,
    max_retries=3,
    autoretry_for=(Exception,),
    retry_backoff=True,
    soft_time_limit=60,
    time_limit=120,
)
def parse_expert_resume(self, expert_id: str, s3_key: str):
    """
    Downloads a resume from S3, sends it to the Anthropic API for skill
    extraction, and updates the expert's skill_vector.

    Always runs in Celery — LLM calls block for 2-10s and must never run
    in the request/response cycle.
    """
    from django.conf import settings

    import anthropic

    from apps.accounts.services import update_expert_skill_vector

    try:
        resume_text = _download_from_s3(s3_key, settings.AWS_S3_BUCKET)
        skill_vector = _parse_resume_with_anthropic(resume_text, settings.ANTHROPIC_API_KEY)
        update_expert_skill_vector(expert_id, skill_vector)
        logger.info("Resume parsed for expert %s: %d skills extracted", expert_id, len(skill_vector))
    except Exception as exc:
        logger.exception("Resume parse failed for expert %s: %s", expert_id, exc)
        raise


def _download_from_s3(s3_key: str, bucket: str) -> str:
    """Download and extract text from S3-stored resume."""
    import boto3

    s3 = boto3.client("s3")
    response = s3.get_object(Bucket=bucket, Key=s3_key)
    return response["Body"].read().decode("utf-8", errors="replace")


def _parse_resume_with_anthropic(resume_text: str, api_key: str) -> dict:
    """Call Anthropic Claude to extract a structured skill vector."""
    import json

    import anthropic

    if not api_key:
        logger.warning("ANTHROPIC_API_KEY not set — returning empty skill vector")
        return {}

    client = anthropic.Anthropic(api_key=api_key)

    system_prompt = """You are a resume skill extractor. Given a resume, output ONLY a JSON object
mapping skill names (lowercase, snake_case) to proficiency scores (0.0 to 1.0).
Example: {"python": 0.9, "machine_learning": 0.8, "sql": 0.7}
Output only valid JSON, nothing else."""

    response = client.messages.create(
        model="claude-opus-4-7",
        max_tokens=512,
        system=system_prompt,
        messages=[{"role": "user", "content": resume_text[:8000]}],
    )

    raw = response.content[0].text.strip()
    try:
        skills = json.loads(raw)
        return {
            k: max(0.0, min(1.0, float(v)))
            for k, v in skills.items()
            if isinstance(v, (int, float))
        }
    except (json.JSONDecodeError, ValueError):
        logger.error("Anthropic returned unparseable JSON: %s", raw[:200])
        return {}
