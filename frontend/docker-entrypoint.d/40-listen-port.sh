#!/bin/sh
# Bind nginx to every port this service has plausibly been routed to.
#
# Railway's edge proxy talks to one target port per domain. If that port does
# not match the listener, every request returns 502 "Application failed to
# respond" even though the container is perfectly healthy — which is exactly
# what happened when this service moved from the Vite dev server (5173) to
# nginx. Rather than depend on one exact value, listen on all candidates:
#   $PORT  - injected by Railway when it manages the port
#   8080   - the image default / EXPOSE in the Dockerfile
#   5173   - the old Vite dev server port, still likely set on the domain
#   80     - stock nginx, the fallback if the platform ignores EXPOSE
# Duplicates are collapsed, so running with PORT=8080 yields a single listener.
#
# Runs from /docker-entrypoint.d/, after 20-envsubst-on-templates.sh has
# replaced ${...} in default.conf, so __LISTEN__ is the only token left.
set -eu

PORTS="${PORT:-8080} 8080 5173 80"
listens=""
for port in $PORTS; do
    case " $listens " in
        *" listen $port; "*) continue ;;
    esac
    listens="$listens listen $port;"
done

sed -i "s|__LISTEN__|$listens|" /etc/nginx/conf.d/default.conf
