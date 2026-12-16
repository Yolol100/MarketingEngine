#!/usr/bin/env bash
# Disposable WordPress + Mailpit smoke test. Never load customer files or credentials.
set -Eeuo pipefail
umask 077
command -v podman >/dev/null
: "${WP_QA_IMAGE:=docker.io/library/wordpress@sha256:5514072bf6fadd563e98959724880fbc0afb99455a8644e878d373aabf7706d5}"
: "${DB_QA_IMAGE:=docker.io/library/mariadb@sha256:725f7c42fe4297b8000f64d24234a0cab701e65865eee61e46ed7a503b726811}"
: "${MAIL_QA_IMAGE:=docker.io/axllent/mailpit@sha256:1f1a10999bb1ff72519f4d2693b1e08d878dd90f3beeb6abb5ecf1889f960721}"
for image in "$WP_QA_IMAGE" "$DB_QA_IMAGE" "$MAIL_QA_IMAGE"; do
  if ! podman image exists "$image"; then
    printf 'Missing cached image: %s\nDownload the pinned version intentionally before running this lab.\n' "$image" >&2
    exit 1
  fi
done
rand() { od -An -N16 -tx1 /dev/urandom | tr -d ' \n'; }
run="webactueel-wpqa-$(rand)"
app="$run-wp"; db="$run-db"; mail="$run-mail"; wpvol="$run-wpvol"; dbvol="$run-dbvol"
cleanup() {
  local code=$? residue=0
  trap - EXIT
  if podman pod exists "$run"; then podman pod rm --force "$run" >/dev/null || residue=1; fi
  for vol in "$wpvol" "$dbvol"; do
    if podman volume exists "$vol"; then podman volume rm "$vol" >/dev/null || residue=1; fi
  done
  if podman pod exists "$run" || podman volume exists "$wpvol" || podman volume exists "$dbvol"; then residue=1; fi
  if (( residue != 0 )); then printf 'FAIL cleanup %s\n' "$run" >&2; exit 1; fi
  printf 'PASS cleanup: no test pod or volumes remain\n'
  exit "$code"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
root_pw="$(rand)"; app_pw="$(rand)"; admin_pw="$(rand)"
podman pod create --name "$run" --network none >/dev/null
podman volume create "$wpvol" >/dev/null
podman volume create "$dbvol" >/dev/null
podman run -d --pull=never --pod "$run" --name "$db" --pids-limit 160 --memory 512m \
  -e MARIADB_DATABASE=wpqa -e MARIADB_USER=wpqa -e "MARIADB_PASSWORD=$app_pw" \
  -e "MARIADB_ROOT_PASSWORD=$root_pw" -v "$dbvol:/var/lib/mysql" "$DB_QA_IMAGE" \
  --bind-address=127.0.0.1 >/dev/null
podman run -d --pull=never --pod "$run" --name "$mail" --pids-limit 64 --memory 128m \
  --read-only --tmpfs /tmp:rw,size=16m "$MAIL_QA_IMAGE" >/dev/null
podman run -d --pull=never --pod "$run" --name "$app" --pids-limit 120 --memory 768m \
  -e WORDPRESS_DB_HOST=127.0.0.1:3306 -e WORDPRESS_DB_NAME=wpqa -e WORDPRESS_DB_USER=wpqa \
  -e "WORDPRESS_DB_PASSWORD=$app_pw" -e "WP_QA_ADMIN_PASSWORD=$admin_pw" \
  -e 'WORDPRESS_CONFIG_EXTRA=define("DISABLE_WP_CRON", true); define("WP_HTTP_BLOCK_EXTERNAL", true); define("DISALLOW_FILE_MODS", true);' \
  -v "$wpvol:/var/www/html" "$WP_QA_IMAGE" >/dev/null
ready=0
for _ in $(seq 1 55); do
  if podman exec "$app" test -f /var/www/html/wp-config.php 2>/dev/null &&
     podman exec "$db" healthcheck.sh --connect --innodb_initialized >/dev/null 2>&1 &&
     podman exec "$app" php -r 'exit(@file_get_contents("http://127.0.0.1:8025/api/v1/messages")===false ? 1 : 0);' 2>/dev/null; then
    ready=1; break
  fi
  sleep 1
done
if (( ready != 1 )); then printf 'FAIL services not ready\n' >&2; exit 1; fi
for container in "$app" "$db" "$mail"; do
  if [[ -n "$(podman port "$container")" ]]; then printf 'FAIL public port\n' >&2; exit 1; fi
done
podman exec -i "$app" php <<'WPQA_PHP'
<?php
function expect_test( $ok, $label ) {
    if ( ! $ok ) { fwrite( STDERR, "FAIL " . $label . PHP_EOL ); exit( 1 ); }
    echo 'PASS ' . $label . PHP_EOL;
}
function inbox() {
    $r = @file_get_contents( 'http://127.0.0.1:8025/api/v1/messages' );
    if ( false === $r ) { throw new RuntimeException( 'Mailpit API unavailable' ); }
    return json_decode( $r, true, 512, JSON_THROW_ON_ERROR );
}
$ifaces = array_values( array_diff( scandir( '/sys/class/net' ), [ '.', '..' ] ) );
expect_test( [ 'lo' ] === $ifaces, 'network namespace has only loopback' );
$_SERVER['HTTP_HOST'] = '127.0.0.1';
$_SERVER['REQUEST_URI'] = '/';
$_SERVER['SERVER_PROTOCOL'] = 'HTTP/1.1';
define( 'WP_INSTALLING', true );
require '/var/www/html/wp-load.php';
require '/var/www/html/wp-admin/includes/upgrade.php';

add_filter( 'pre_wp_mail', '__return_true', PHP_INT_MAX );
wp_install( 'Webactueel QA', 'qa-admin', 'qa-admin@example.invalid', false, '', getenv( 'WP_QA_ADMIN_PASSWORD' ) );
remove_filter( 'pre_wp_mail', '__return_true', PHP_INT_MAX );

expect_test( is_blog_installed(), 'WordPress installed in a disposable database' );
expect_test( false === (bool) get_option( 'blog_public' ), 'test site not indexable' );
expect_test( 0 === (int) inbox()['total'], 'mail inbox empty after setup' );
add_action( 'phpmailer_init', static function ( $m ) {
    $m->isSMTP();
    $m->Host = '127.0.0.1'; $m->Port = 1025; $m->SMTPAuth = false;
    $m->SMTPAutoTLS = false; $m->Timeout = 5;
} );
$key = 'webactueel_lab_booking';
$record = [ 'state' => 'stored', 'fixture' => 'synthetic' ];
expect_test( add_option( $key, $record, '', false ), 'one synthetic booking stored' );
expect_test( ! add_option( $key, $record, '', false ) && get_option( $key ) === $record, 'duplicate rejected and original read back' );
expect_test( wp_mail( 'customer@example.invalid', '[QA] customer receipt', 'Synthetic booking; do not process.' ), 'WordPress customer receipt accepted by SMTP sink' );
expect_test( wp_mail( 'dispatch@example.invalid', '[QA] dispatch notice', 'Synthetic booking; do not dispatch.' ), 'WordPress dispatch notice accepted by SMTP sink' );
$result = inbox();
$subjects = array_column( $result['messages'], 'Subject' );
sort( $subjects );
expect_test( 2 === (int) $result['total'] && [ '[QA] customer receipt', '[QA] dispatch notice' ] === $subjects, 'exactly two expected messages captured by Mailpit' );
WPQA_PHP
printf 'PASS scope: no published ports, no production access; no Elementor or Google attribution claim\n'
