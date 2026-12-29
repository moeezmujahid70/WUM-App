"""AI text generation for WUM.

All AI requests go to the Gmonster server (POST ``verify/ai_response``), which
picks the provider (OpenAI / DeepSeek) and holds the provider keys, so WUM never
needs an API key of its own.

Every sending account runs in its own thread, but the server has few workers and
allows 10 AI requests per minute per login. Requests therefore go out one at a
time and spaced apart, and temporary failures are retried.
"""

import logging
import threading
import time

import requests

logger = logging.getLogger('ai_client')

# Seconds between request starts: about 8.5 per minute, under the server's 10.
MIN_REQUEST_INTERVAL = 7
# Waits before the 2nd and 3rd attempt; together they outlast the 1-minute limit.
RETRY_DELAYS = (20, 45)
# After every attempt failed, let queued emails fail fast instead of each
# spending minutes on a server that is down.
OUTAGE_COOLDOWN = 120

_request_lock = threading.Lock()
_next_request_at = 0.0
_outage_until = 0.0
_outage_reason = ''


class AIError(RuntimeError):
    """AI generation failed; the message is safe to log."""


class AITemporaryError(AIError):
    """A failure that is worth retrying."""


def reset():
    """Forget an earlier outage; call when a sending run starts."""
    global _outage_until
    _outage_until = 0.0


def _config():
    import var
    return var


def _server_prompt(prompt_text, system_prompt):
    # The server endpoint takes a single prompt, so the instructions go in front.
    if not system_prompt:
        return prompt_text
    return '{}\n\n{}'.format(system_prompt.strip(), prompt_text)


def _server_error(response):
    try:
        data = response.json()
    except Exception:
        data = None
    if isinstance(data, dict):
        for key in ('message', 'error', 'error_code'):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return 'HTTP {}'.format(response.status_code)


def _is_temporary(response):
    if response.status_code not in (429, 502, 503, 504):
        return False
    try:
        data = response.json()
    except Exception:
        return True  # rate limiter and gateway pages are HTML
    return not (isinstance(data, dict) and data.get('retryable') is False)


def _check_cancel(config):
    if getattr(config, 'cancel', False):
        raise AIError('Sending was cancelled')


def _wait_until(deadline, config):
    while True:
        _check_cancel(config)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(0.5, remaining))


def _generate_paced(prompt_text, system_prompt, config, session):
    """Send one request at a time, spaced apart, retrying temporary failures."""
    global _next_request_at, _outage_until, _outage_reason
    while not _request_lock.acquire(timeout=0.5):
        _check_cancel(config)
    try:
        if time.monotonic() < _outage_until:
            raise AIError(_outage_reason)
        for delay in (*RETRY_DELAYS, None):
            _wait_until(_next_request_at, config)
            _next_request_at = time.monotonic() + MIN_REQUEST_INTERVAL
            try:
                return _generate_via_server(prompt_text, system_prompt, config, session)
            except AITemporaryError as exc:
                if delay is None:
                    _outage_reason = str(exc)
                    _outage_until = time.monotonic() + OUTAGE_COOLDOWN
                    raise
                logger.warning('%s; retrying in %s seconds', exc, delay)
                _wait_until(time.monotonic() + delay, config)
    finally:
        _request_lock.release()


def _generate_via_server(prompt_text, system_prompt, config, session):
    password = getattr(config, 'login_password', '') or ''
    email = getattr(config, 'login_email', '') or ''
    if not email or not password:
        raise AIError('Not signed in to the Gmonster server; sign in again to use AI mode.')
    try:
        response = session.post(
            config.api + 'verify/ai_response',
            json={
                'email': email,
                'password': password,
                'machine_uuid': getattr(config, 'login_machine_uuid', '') or '',
                'processor_id': getattr(config, 'login_processor_id', '') or '',
                'prompt': _server_prompt(prompt_text, system_prompt),
            },
            timeout=getattr(config, 'openai_timeout', 45) or 45,
        )
    except requests.RequestException as exc:
        raise AITemporaryError(
            'Could not reach the AI server: {}'.format(type(exc).__name__)) from exc

    if _is_temporary(response):
        raise AITemporaryError('AI server error: {}'.format(_server_error(response)))
    if not response.ok:
        raise AIError('AI server error: {}'.format(_server_error(response)))
    try:
        data = response.json()
    except Exception as exc:
        raise AIError('AI server sent an unexpected response') from exc
    if not isinstance(data, dict):
        raise AIError('AI server sent an unexpected response')
    status = data.get('status')
    if status is not None and status != 'ok':
        raise AIError('AI server error: {}'.format(_server_error(response)))
    answer = data.get('answer')
    if not isinstance(answer, str) or not answer.strip():
        raise AIError('AI server returned an empty answer')
    return answer


def generate_text(prompt_text, system_prompt=None, *, config=None, session=requests):
    """Return generated text, or raise AIError. May wait for its turn."""
    config = config or _config()
    return _generate_paced(prompt_text, system_prompt, config, session)
