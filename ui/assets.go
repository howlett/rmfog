//go:build !ci

package rmfakecloud

import "embed"

//go:embed web/*
var Assets embed.FS
