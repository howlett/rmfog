//go:build cairo

package export

import (
	"bytes"
	"compress/zlib"
	"errors"
	"io"
	"math"
	"os"
	"path/filepath"
	"regexp"
	"testing"

	rm "github.com/joagonca/rmc-go/internal/rmbytes"
	"github.com/joagonca/rmc-go/parser"
	"github.com/ungerik/go-cairo"
)

var (
	streamRe = regexp.MustCompile(`(?s)stream\r?\n(.*?)endstream`)
	pageRe   = regexp.MustCompile(`/Type\s*/Page[^s]`)
	strokeRe = regexp.MustCompile(`(?m)(^| )S$`)
)

// inflated is the PDF with its compressed streams, cairo's object streams
// among them, appended inflated
func inflated(pdf []byte) []byte {
	all := append([]byte{}, pdf...)
	for _, m := range streamRe.FindAllSubmatch(pdf, -1) {
		r, err := zlib.NewReader(bytes.NewReader(m[1]))
		if err != nil {
			continue
		}
		data, _ := io.ReadAll(r)
		all = append(append(all, '\n'), data...)
	}
	return all
}

// pdfCounts returns the pages and the stroke operators of a PDF
func pdfCounts(pdf []byte) (pages, strokes int) {
	all := inflated(pdf)
	return len(pageRe.FindAll(all, -1)), len(strokeRe.FindAll(all, -1))
}

func pdfOf(t *testing.T, tree *parser.SceneTree) []byte {
	t.Helper()
	var out bytes.Buffer
	if err := ExportToPDFCairo(tree, &out); err != nil {
		t.Fatal(err)
	}
	return out.Bytes()
}

// The samples render as before: one page each, with the same strokes, and
// all of them together as one page each.
func TestSamplesPDF(t *testing.T) {
	var trees []*parser.SceneTree
	total := 0
	for _, s := range samples {
		tree := readSample(t, s.file)
		trees = append(trees, tree)
		total += s.strokes

		pages, strokes := pdfCounts(pdfOf(t, tree))
		if pages != 1 || strokes != s.strokes {
			t.Errorf("%s: %d pages and %d strokes, want 1 and %d", s.file, pages, strokes, s.strokes)
		}
	}

	var out bytes.Buffer
	if err := ExportToMultipagePDFCairo(trees, &out); err != nil {
		t.Fatal(err)
	}
	pages, strokes := pdfCounts(out.Bytes())
	if pages != len(samples) || strokes != total {
		t.Errorf("multipage: %d pages and %d strokes, want %d and %d", pages, strokes, len(samples), total)
	}
}

// The notebooks in tests/ come out as many pages as their .content lists
func TestNotebooksPDF(t *testing.T) {
	for _, name := range []string{"multi1", "multi2"} {
		files, _ := filepath.Glob(filepath.Join("..", "tests", name, "*.rm"))
		files, _ = parser.OrderFilesByContent(files, filepath.Join("..", "tests", name+".content"))
		var trees []*parser.SceneTree
		for _, f := range files {
			trees = append(trees, readSample(t, filepath.Join(name, filepath.Base(f))))
		}
		var out bytes.Buffer
		if err := ExportToMultipagePDFCairo(trees, &out); err != nil {
			t.Fatal(err)
		}
		if pages, _ := pdfCounts(out.Bytes()); pages != 2 || len(files) != 2 {
			t.Errorf("%s: %d pages from %d files, want 2", name, pages, len(files))
		}
	}
}

func textAndStroke(t *testing.T, text string) *parser.SceneTree {
	t.Helper()
	data := rm.File(
		rm.RootText(-400, 100, 800, rm.TextItem(rm.CrdtID{Part1: 1, Part2: 16}, rm.String(text))),
		rm.SceneTree(rm.CrdtID{Part1: 0, Part2: 11}, rm.Root),
		rm.GroupItem(rm.Root, rm.CrdtID{Part1: 0, Part2: 13}, rm.CrdtID{Part1: 0, Part2: 11}),
		rm.LineItem(rm.CrdtID{Part1: 0, Part2: 11}, rm.CrdtID{Part1: 1, Part2: 100},
			rm.LineBody(4, 0, 2, rm.Points(rm.Point{X: 1, Y: 1}, rm.Point{X: 50, Y: 60}))),
	)
	tree, err := parser.ReadSceneTree(bytes.NewReader(data))
	if err != nil {
		t.Fatal(err)
	}
	return tree
}

// One invalid UTF-8 byte in the text put the original's cairo context in
// a lasting error: the strokes after it, and every later page, were lost,
// and the PDF still came back as a success.
func TestBadTextKeepsInk(t *testing.T) {
	for _, text := range []string{"fine", "bad \xff byte", "nul\x00here", "\xed\xa0\x80"} {
		tree := textAndStroke(t, text)
		pages, strokes := pdfCounts(pdfOf(t, tree))
		if pages != 1 || strokes != 1 {
			t.Errorf("text %q: %d pages and %d strokes, want 1 and 1", text, pages, strokes)
		}

		var out bytes.Buffer
		trees := []*parser.SceneTree{tree, textAndStroke(t, "fine")}
		if err := ExportToMultipagePDFCairo(trees, &out); err != nil {
			t.Fatal(err)
		}
		pages, strokes = pdfCounts(out.Bytes())
		if pages != 2 || strokes != 2 {
			t.Errorf("text %q then a page: %d pages and %d strokes, want 2 and 2", text, pages, strokes)
		}
	}
}

// cairoError reports what cairo would otherwise keep to itself
func TestCairoError(t *testing.T) {
	path := filepath.Join(t.TempDir(), "out.pdf")
	surface := cairo.NewPDFSurface(path, 100, 100, cairo.PDF_VERSION_1_5)
	defer surface.Destroy()
	if err := cairoError(surface); err != nil {
		t.Fatal(err)
	}
	surface.ShowText("\xff")
	if err := cairoError(surface); err == nil {
		t.Error("invalid UTF-8 not reported")
	}

	// A PDF that cannot be written
	surface = cairo.NewPDFSurface(filepath.Join(t.TempDir(), "gone", "out.pdf"), 100, 100, cairo.PDF_VERSION_1_5)
	defer surface.Destroy()
	surface.Finish()
	if err := cairoError(surface); err == nil {
		t.Error("write error not reported")
	}
}

// A tree built by hand skips the parser's checks; a page cairo cannot draw
// is still refused.
func TestPageTooLarge(t *testing.T) {
	for _, x := range []float32{3e7, float32(math.Inf(1)), float32(math.NaN())} {
		root := parser.NewEmptyGroup(parser.CrdtID{Part1: 0, Part2: 1})
		root.Children.Add(parser.CrdtSequenceItem{Value: &parser.Line{
			Tool:   parser.PenFineliner1,
			Points: []parser.Point{{X: 0, Y: 0}, {X: x, Y: 10}},
		}})
		err := ExportToPDFCairo(&parser.SceneTree{Root: root}, &bytes.Buffer{})
		if err == nil {
			t.Errorf("point at %v drawn", x)
		}
	}
}

func TestDeepTreeRefusedPDF(t *testing.T) {
	root := parser.NewEmptyGroup(parser.CrdtID{Part1: 0, Part2: 1})
	g := root
	for i := 0; i < 1000; i++ {
		child := parser.NewEmptyGroup(parser.CrdtID{Part1: 2, Part2: uint64(i)})
		g.Children.Add(parser.CrdtSequenceItem{Value: child})
		g = child
	}
	err := ExportToPDFCairo(&parser.SceneTree{Root: root}, &bytes.Buffer{})
	if !errors.Is(err, errTooDeep) {
		t.Errorf("got %v, want %v", err, errTooDeep)
	}
}

// No temporary PDF is left behind, whether the export works or not
func TestNoTempFilesLeft(t *testing.T) {
	dir := t.TempDir()
	t.Setenv("TMPDIR", dir)
	pdfOf(t, readSample(t, "highlighter_colour.rm"))
	root := parser.NewEmptyGroup(parser.CrdtID{Part1: 0, Part2: 1})
	g := root
	for i := 0; i < 100; i++ {
		child := parser.NewEmptyGroup(parser.CrdtID{Part1: 2, Part2: uint64(i)})
		g.Children.Add(parser.CrdtSequenceItem{Value: child})
		g = child
	}
	if err := ExportToPDFCairo(&parser.SceneTree{Root: root}, &bytes.Buffer{}); err == nil {
		t.Fatal("deep tree drawn")
	}
	if left, _ := os.ReadDir(dir); len(left) != 0 {
		t.Errorf("left %d files in TMPDIR", len(left))
	}
}
