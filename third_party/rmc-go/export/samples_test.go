package export

import (
	"bytes"
	"errors"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
	"time"
	"unicode/utf8"

	rm "github.com/joagonca/rmc-go/internal/rmbytes"
	"github.com/joagonca/rmc-go/parser"
)

// samples are the files in tests/, with what v1.1.1 plus c5a2ecc (the
// version before hardening) made of them: the SVG's viewBox, the strokes
// drawn (polylines in the SVG, stroke operators in the PDF) and the groups.
var samples = []struct {
	file    string
	viewBox string
	strokes int
	groups  int
}{
	{"ballpoint_all_colours.rm", "-223.6 0.0 447.6 596.7", 163, 2},
	{"highlighter_all_colours.rm", "-223.6 0.0 447.6 596.7", 6, 2},
	{"highlighter_and_text_colour.rm", "-405.9 0.0 629.8 910.8", 43, 5},
	{"highlighter_colour.rm", "-223.6 0.0 447.6 596.7", 43, 2},
	{"marker_and_brush.rm", "-223.6 0.0 447.6 596.7", 291, 2},
	{"pen_with_shapes_and_text_boxes_bullets.rm", "-405.9 -15.8 629.8 815.1", 121, 8},
	{"multi1/multipage_page1.rm", "-223.6 0.0 447.6 596.7", 336, 2},
	{"multi1/multipage_page2.rm", "-223.6 0.0 447.6 596.7", 664, 2},
	{"multi2/611007e8-5642-4a16-abbc-899d40e8045b.rm", "-223.6 0.0 447.6 596.7", 14, 2},
	{"multi2/a2252521-4421-41ba-b3cb-e69a8d6f76d9.rm", "-258.1 0.0 516.3 688.1", 204, 2},
}

var viewBoxRe = regexp.MustCompile(`viewBox="([^"]*)"`)
var groupRe = regexp.MustCompile(`<g id="CrdtID\(\d+, \d+\)"`)

func readSample(t *testing.T, file string) *parser.SceneTree {
	t.Helper()
	data, err := os.ReadFile(filepath.Join("..", "tests", file))
	if err != nil {
		t.Fatal(err)
	}
	tree, err := parser.ReadSceneTree(bytes.NewReader(data))
	if err != nil {
		t.Fatalf("%s: %v", file, err)
	}
	return tree
}

func svgOf(t *testing.T, tree *parser.SceneTree) string {
	t.Helper()
	var out bytes.Buffer
	if err := ExportToSVG(tree, &out); err != nil {
		t.Fatal(err)
	}
	return out.String()
}

// The samples render as before: one page of the same size, with the same
// strokes and each group drawn once.
func TestSamplesSVG(t *testing.T) {
	for _, s := range samples {
		svg := svgOf(t, readSample(t, s.file))
		if n := strings.Count(svg, "<svg "); n != 1 {
			t.Errorf("%s: %d pages", s.file, n)
		}
		if m := viewBoxRe.FindStringSubmatch(svg); m == nil || m[1] != s.viewBox {
			t.Errorf("%s: viewBox %v, want %q", s.file, m, s.viewBox)
		}
		if n := strings.Count(svg, "<polyline "); n != s.strokes {
			t.Errorf("%s: %d strokes, want %d", s.file, n, s.strokes)
		}
		ids := groupRe.FindAllString(svg, -1)
		if len(ids) != s.groups {
			t.Errorf("%s: %d groups, want %d", s.file, len(ids), s.groups)
		}
		seen := map[string]bool{}
		for _, id := range ids {
			if seen[id] {
				t.Errorf("%s: %s drawn twice", s.file, id)
			}
			seen[id] = true
		}
	}
}

// The review found every layer linked twice, by its scene tree block and
// its group item, drawing the highlighter at about 0.51 opacity for 0.3.
// The group item was lost to a short peek, so the sample came out right;
// now the group item links it and the scene tree block does not.
func TestHighlighterDrawnOnce(t *testing.T) {
	tree := readSample(t, "highlighter_colour.rm")
	highlights := 0
	var count func(g *parser.Group)
	count = func(g *parser.Group) {
		for _, it := range g.Children.Items {
			switch v := it.Value.(type) {
			case *parser.Group:
				count(v)
			case *parser.Line:
				if v.Tool.IsHighlighter() {
					highlights++
				}
			}
		}
	}
	count(tree.Root)
	if len(tree.Root.Children.Items) != 1 || highlights != 2 {
		t.Fatalf("root has %d children and %d highlights, want 1 and 2",
			len(tree.Root.Children.Items), highlights)
	}

	svg := svgOf(t, tree)
	if n := strings.Count(svg, "opacity:0.300"); n != highlights {
		t.Errorf("%d highlighter strokes drawn, want %d", n, highlights)
	}
	if n := strings.Count(svg, `<g id="CrdtID(0, 11)"`); n != 1 {
		t.Errorf("layer drawn %d times", n)
	}
}

// A chain of groups deeper than parser.MaxTreeDepth, which the parser
// takes when it is linked from the bottom up, is refused by the walks.
func TestDeepTreeRefused(t *testing.T) {
	root := parser.NewEmptyGroup(parser.CrdtID{Part1: 0, Part2: 1})
	g := root
	for i := 0; i < 100000; i++ {
		child := parser.NewEmptyGroup(parser.CrdtID{Part1: 2, Part2: uint64(i)})
		g.Children.Add(parser.CrdtSequenceItem{Value: child})
		g = child
	}
	tree := &parser.SceneTree{Root: root}

	start := time.Now()
	if err := ExportToSVG(tree, &bytes.Buffer{}); !errors.Is(err, errTooDeep) {
		t.Errorf("got %v, want %v", err, errTooDeep)
	}
	if d := time.Since(start); d > 5*time.Second {
		t.Errorf("took %v", d)
	}
}

func TestCleanText(t *testing.T) {
	cases := map[string]string{
		"plain text":      "plain text",
		"bad \xff byte":   "bad � byte",
		"cut \xe2\x82":    "cut �",
		"nul\x00inside":   "nul inside",
		"tab\tand\x01":    "tab and ",
		"émoji 😀 ☑":       "émoji 😀 ☑",
		"\xed\xa0\x80sur": "�sur",
	}
	for in, want := range cases {
		if got := cleanText(in); got != want {
			t.Errorf("cleanText(%q) = %q, want %q", in, got, want)
		}
	}
}

// Text with invalid UTF-8 and a NUL still makes a well-formed SVG, and the
// stroke on the page is still drawn.
func TestBadTextSVG(t *testing.T) {
	data := rm.File(
		rm.RootText(-400, 100, 800,
			rm.TextItem(rm.CrdtID{Part1: 1, Part2: 16}, rm.String("bad \xff\xfe text\nnul\x00here"))),
		rm.SceneTree(rm.CrdtID{Part1: 0, Part2: 11}, rm.Root),
		rm.GroupItem(rm.Root, rm.CrdtID{Part1: 0, Part2: 13}, rm.CrdtID{Part1: 0, Part2: 11}),
		rm.LineItem(rm.CrdtID{Part1: 0, Part2: 11}, rm.CrdtID{Part1: 1, Part2: 100},
			rm.LineBody(2, 0, 2, rm.Points(rm.Point{X: 1, Y: 1}, rm.Point{X: 50, Y: 60}))),
	)
	tree, err := parser.ReadSceneTree(bytes.NewReader(data))
	if err != nil {
		t.Fatal(err)
	}
	svg := svgOf(t, tree)
	if !utf8.ValidString(svg) || strings.ContainsRune(svg, 0) {
		t.Error("SVG has invalid UTF-8 or a NUL")
	}
	if !strings.Contains(svg, "bad � text") || !strings.Contains(svg, "nul here") {
		t.Error("text missing")
	}
	if n := strings.Count(svg, "<polyline "); n != 1 {
		t.Errorf("%d strokes, want 1", n)
	}
}
