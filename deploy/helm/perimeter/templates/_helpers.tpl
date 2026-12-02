{{/* Registry image when global.imageRegistry is set, otherwise the local image name. */}}
{{- define "perimeter.image" -}}
{{- if .root.Values.global.imageRegistry -}}
{{- printf "%s/perimeter/%s:%s" .root.Values.global.imageRegistry .name (required "global.imageTag is required with global.imageRegistry" .root.Values.global.imageTag) -}}
{{- else -}}
{{- .local -}}
{{- end -}}
{{- end -}}
