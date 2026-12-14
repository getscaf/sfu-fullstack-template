#!/usr/bin/env bash
# Run after Copier creates the development cluster on a template CI runner.
set -euo pipefail

: "${KUBECONFIG:?Use the isolated template CI kubeconfig}"
context="$(python3 -c 'from e2e.targets import Project; print(Project.load().context)')"
if [[ "$context" != kind-* || "$(kubectl config current-context)" != "$context" ]]; then
    echo "Expected the generated project's active kind context $context" >&2
    exit 1
fi
cluster="${context#kind-}"
export TILT_PORT="${TILT_PORT:-10350}"
log=e2e/reports/existing-tilt.log
mkdir -p "$(dirname "$log")"

cleanup() {
    local status=$?
    trap - EXIT
    if [[ -n "${tilt_pid:-}" ]]; then
        kill -TERM "$tilt_pid" 2>/dev/null || true
        local deadline=$((SECONDS + 10))
        while kill -0 "$tilt_pid" 2>/dev/null && (( SECONDS < deadline )); do
            sleep 1
        done
        kill -KILL "$tilt_pid" 2>/dev/null || true
        wait "$tilt_pid" 2>/dev/null || true
    fi
    if ! kind delete cluster --name "$cluster" --kubeconfig "$KUBECONFIG"; then
        echo "Could not delete $cluster" >&2
        if (( status == 0 )); then
            status=1
        fi
    fi
    exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

tilt up --context "$context" --host localhost --port "$TILT_PORT" >"$log" 2>&1 &
tilt_pid=$!
deadline=$((SECONDS + 60))
until tilt get uiresource backend >/dev/null 2>&1; do
    if ! kill -0 "$tilt_pid" 2>/dev/null || (( SECONDS >= deadline )); then
        echo "Tilt did not load the backend resource. See $log" >&2
        exit 1
    fi
    sleep 1
done
workloads="$(python3 -c 'from e2e.targets import Project; print("\n".join(Project.load().workloads))')"
resources=("uiresource/(Tiltfile)")
while IFS= read -r workload; do
    resources+=("uiresource/${workload#*/}")
done <<< "$workloads"
tilt wait "${resources[@]}" --for=create --for=condition=Ready --timeout=20m

deadline=$((SECONDS + 120))
until curl --noproxy '*' --fail --silent --max-time 3 http://localhost:8000/readiness >/dev/null; do
    if (( SECONDS >= deadline )); then
        echo "Django did not become ready. See $log" >&2
        exit 1
    fi
    sleep 1
done

bash e2e/scripts/e2e-run.sh --existing
