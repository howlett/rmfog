//go:build cairo

package rmc

import (
	"strings"
	"testing"
)

func init() {
	formats = append(formats, FormatPDF)
}

// The crafted pages that render, all in one notebook
func TestCraftedNotebook(t *testing.T) {
	var pages [][]byte
	for _, c := range crafted {
		if !c.wantErr {
			pages = append(pages, c.data)
		}
	}
	out, err := ConvertMultipleFromBytes(pages, nil)
	if err != nil {
		t.Fatal(err)
	}
	if !strings.HasPrefix(string(out), "%PDF") {
		t.Fatal("not a PDF")
	}
}
