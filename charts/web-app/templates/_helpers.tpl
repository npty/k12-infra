{{/*
Image tag: required, and never `latest`. Deploy immutable git-sha tags so a
new build changes the manifest and ArgoCD rolls the pod (see CLAUDE.md).
*/}}
{{- define "web-app.imageTag" -}}
{{- $tag := required "image.tag is required: use an immutable git sha, never latest" (toString .Values.image.tag) -}}
{{- if eq $tag "latest" -}}
{{- fail "image.tag must not be latest: use an immutable git sha (see CLAUDE.md)" -}}
{{- end -}}
{{- $tag -}}
{{- end -}}
