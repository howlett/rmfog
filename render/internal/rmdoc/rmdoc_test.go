package rmdoc

import (
	"archive/zip"
	"bytes"
	"os"
	"reflect"
	"testing"

	"rmrender/internal/exporter"
)

// a real page from a tablet, from the hardened rmc-go's samples
const samplePage = "../../../third_party/rmc-go/tests/highlighter_colour.rm"

func zipOf(t *testing.T, files map[string][]byte) []byte {
	t.Helper()
	var buf bytes.Buffer
	zw := zip.NewWriter(&buf)
	for name, body := range files {
		w, err := zw.Create(name)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := w.Write(body); err != nil {
			t.Fatal(err)
		}
	}
	if err := zw.Close(); err != nil {
		t.Fatal(err)
	}
	return buf.Bytes()
}

// A notebook as ExportRmDoc zips one: the pages in the content file's order, a page
// listed without a .rm file left blank in its place, a deleted page left out.
func TestReadNotebook(t *testing.T) {
	page, err := os.ReadFile(samplePage)
	if err != nil {
		t.Fatal(err)
	}
	archive := zipOf(t, map[string][]byte{
		"doc.content": []byte(`{"cPages": {"pages": [
			{"id": "a", "template": {"value": "Lined"}},
			{"id": "b", "template": {"value": "Blank"}},
			{"id": "c", "deleted": {"value": 1}},
			{"id": "d"}]}}`),
		"doc.metadata": []byte(`{"visibleName": "Notes", "type": "DocumentType"}`),
		"doc/a.rm":     page,
		"doc/d.rm":     page,
		"doc/c.rm":     page,
	})
	doc, err := Read(archive)
	if err != nil {
		t.Fatal(err)
	}
	if doc.Name != "Notes" || doc.Type != "notebook" || doc.Payload != nil {
		t.Errorf("name %q, type %q, payload %v", doc.Name, doc.Type, doc.Payload != nil)
	}
	if len(doc.Pages) != 3 {
		t.Fatalf("%d pages, want 3 (a, blank b, d; c deleted)", len(doc.Pages))
	}
	if doc.Pages[0].Version != exporter.VersionV6 || doc.Pages[0].Template != "Lined" {
		t.Errorf("page 1: version %v, template %q", doc.Pages[0].Version, doc.Pages[0].Template)
	}
	if doc.Pages[1].Data != nil {
		t.Errorf("page 2 has no .rm file and should be blank")
	}
	if got := doc.Written(); !reflect.DeepEqual(got, []int{1, 3}) {
		t.Errorf("written %v, want [1 3]", got)
	}
}

// A PDF with writing on its first page: the PDF is the payload, the type is the content's.
func TestReadPDF(t *testing.T) {
	page, err := os.ReadFile(samplePage)
	if err != nil {
		t.Fatal(err)
	}
	archive := zipOf(t, map[string][]byte{
		"doc.content": []byte(`{"fileType": "pdf", "pages": ["p1", "p2"]}`),
		"doc.pdf":     []byte("%PDF-1.4 not a real one"),
		"doc/p1.rm":   page,
	})
	doc, err := Read(archive)
	if err != nil {
		t.Fatal(err)
	}
	if doc.Type != "pdf" || doc.Payload == nil || len(doc.Pages) != 2 {
		t.Errorf("type %q, payload %v, %d pages", doc.Type, doc.Payload != nil, len(doc.Pages))
	}
	if got := doc.Written(); !reflect.DeepEqual(got, []int{1}) {
		t.Errorf("written %v, want [1]", got)
	}
}

func TestReadRefusesWhatIsNotAZip(t *testing.T) {
	if _, err := Read([]byte("not a zip")); err == nil {
		t.Error("read a non-zip without an error")
	}
	if _, err := Read(zipOf(t, map[string][]byte{"doc.content": []byte("{not json")})); err == nil {
		t.Error("read a broken content file without an error")
	}
}
