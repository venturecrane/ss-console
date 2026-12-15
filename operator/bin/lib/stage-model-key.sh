# shellcheck shell=bash
# The seat's Anthropic key (ADR 0062 §2: one workspace per customer is the cost
# boundary). Sourced by provision-customer.sh, which provides log,
# stage_secret_from_env and prompt_and_set.
#
# The per-seat key ANTHROPIC_API_KEY__<CUSTOMER_ID> always wins. Without one, the
# plain ANTHROPIC_API_KEY in /ss is SMD's own, and reprovision.sh injects all of
# /ss, so falling through to it billed SMD for a client's usage without a word.
# Only a seat SMD owns may use it. A client seat, or one whose purpose cannot be
# read, keeps whatever key its Machine already holds; a new one is left without,
# and bootstrap's REQUIRED_ENV check refuses to boot it.

# stage_model_key <slug> <customer_id>
stage_model_key() {
  local slug="$1" customer_id="$2" key_name purpose
  # The laptop's own python3 has no PyYAML; the provisioner reads YAML through uv.
  local -a py=(uv run --quiet --with pyyaml python3)
  [ -z "${MODEL_KEY_PYTHON:-}" ] || py=("${MODEL_KEY_PYTHON}")
  key_name="ANTHROPIC_API_KEY__$(printf '%s' "${customer_id}" | tr '[:lower:]-' '[:upper:]_' | tr -cd 'A-Z0-9_')"
  if [ -n "${!key_name:-}" ]; then
    stage_secret_from_env ANTHROPIC_API_KEY "${!key_name}" "per-seat Anthropic workspace key (${key_name})"
    return 0
  fi
  purpose="$("${py[@]}" "$(dirname "${BASH_SOURCE[0]}")/seat_purpose.py" purpose "${slug}" 2>/dev/null)" || purpose="unknown"
  case "${purpose}" in
    internal | demo | release-twin)
      prompt_and_set ANTHROPIC_API_KEY "Anthropic API key for hermes-${slug}"
      ;;
    *)
      log "WARN: ${key_name} is not in /ss and ${slug} is not SMD's own seat (purpose: ${purpose}). ANTHROPIC_API_KEY is left as it is; SMD's key is never staged here. Vault the client's key under that name and run again."
      ;;
  esac
}
