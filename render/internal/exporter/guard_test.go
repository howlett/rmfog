//go:build cairo

package exporter

import (
	"bytes"
	"os"
	"testing"

	"github.com/pdfcpu/pdfcpu/pkg/api"

	"rmrender/internal/templates"
)

// crashing stands in for any parser that panics: the template reader, here
type crashing struct{}

func (crashing) Template(string) (*templates.Template, error) {
	panic("a parser crashed")
}

// A page that crashes comes out blank and the rest of the document still renders.
func TestRenderPagesSurvivesACrash(t *testing.T) {
	page, err := os.ReadFile("../../../third_party/rmc-go/tests/highlighter_colour.rm")
	if err != nil {
		t.Fatal(err)
	}
	pages := []Page{
		{Data: page, Version: VersionV6, Template: "Lined"}, // asks the crashing source
		{Data: page, Version: VersionV6},                    // no template: renders
	}
	var out bytes.Buffer
	if err := RenderPages(pages, nil, crashing{}, &out); err != nil {
		t.Fatalf("a crash on one page failed the document: %v", err)
	}
	n, err := api.PageCount(bytes.NewReader(out.Bytes()), nil)
	if err != nil {
		t.Fatal(err)
	}
	if n != 2 {
		t.Errorf("%d pages, want 2 (the crashed one blank)", n)
	}
}
