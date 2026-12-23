package rmc

import (
	"math"
	"regexp"
	"strconv"
	"strings"
	"testing"
	"time"
	"unicode/utf8"

	rm "github.com/joagonca/rmc-go/internal/rmbytes"
)

// formats are what the crafted files are rendered to; a cairo build adds
// PDF (rmc_cairo_test.go)
var formats = []Format{FormatSVG}

// IDs past 127 take two varuint bytes, which let the original see the
// group items linking them; it missed those of one byte
var (
	layer = rm.CrdtID{Part1: 0, Part2: 11}
	a     = rm.CrdtID{Part1: 2, Part2: 300}
	b     = rm.CrdtID{Part1: 2, Part2: 301}
)

func item(n uint64) rm.CrdtID {
	return rm.CrdtID{Part1: 1, Part2: 1000 + n}
}

func line(parent rm.CrdtID, n uint64, tool uint32, thickness float64, points ...rm.Point) []byte {
	return rm.LineItem(parent, item(n), rm.LineBody(tool, 0, thickness, rm.Points(points...)))
}

var good = []rm.Point{{X: 10, Y: 20, Width: 8, Pressure: 100}, {X: 30, Y: 40, Width: 8, Pressure: 100}}

// withLayer is a page with a layer holding one good stroke, then blocks
func withLayer(blocks ...[]byte) []byte {
	page := [][]byte{
		rm.SceneTree(layer, rm.Root),
		rm.GroupItem(rm.Root, item(0), layer),
		line(layer, 1, 4, 2, good...),
	}
	return rm.File(append(page, blocks...)...)
}

// chain links levels of groups one under the other, each twice if twice,
// by scene tree blocks if byTree or else by group items
func chain(levels int, twice, byTree, bottomUp bool) []byte {
	var blocks [][]byte
	prev := rm.Root
	for i := 0; i < levels; i++ {
		next := rm.CrdtID{Part1: 2, Part2: uint64(1000 + i)}
		link := rm.GroupItem(prev, item(uint64(2*i)), next)
		if byTree {
			link = rm.SceneTree(next, prev)
		}
		blocks = append(blocks, link)
		if twice {
			blocks = append(blocks, link)
		}
		prev = next
	}
	blocks = append(blocks, line(prev, 9999, 4, 2, good...))
	if bottomUp {
		for i, j := 0, len(blocks)-1; i < j; i, j = i+1, j-1 {
			blocks[i], blocks[j] = blocks[j], blocks[i]
		}
	}
	return rm.File(blocks...)
}

func text(x, y float64, width float32, str []byte) []byte {
	return rm.RootText(x, y, width, rm.TextItem(item(500), str))
}

var nan32, inf32 = float32(math.NaN()), float32(math.Inf(1))

// crafted are the review's inputs and their kin.  wantErr says the page is
// refused; the others render, dropping what is bad.
var crafted = []struct {
	name    string
	data    []byte
	wantErr bool
}{
	{"root its own parent, 67 bytes", rm.File(rm.SceneTree(rm.Root, rm.Root)), false},
	{"root its own group item", withLayer(rm.GroupItem(rm.Root, item(2), rm.Root)), false},
	{"loop of two by tree blocks", withLayer(rm.SceneTree(a, b), rm.SceneTree(b, a), rm.SceneTree(a, rm.Root)), false},
	{"loop of two by group items", withLayer(rm.GroupItem(a, item(2), b), rm.GroupItem(b, item(3), a),
		rm.GroupItem(rm.Root, item(4), a)), false},
	{"group listed twice", withLayer(rm.GroupItem(rm.Root, item(2), a), rm.GroupItem(rm.Root, item(3), a),
		line(a, 4, 4, 2, good...)), false},
	{"shared subgroups by tree blocks, 2^40 walks", chain(40, true, true, false), false},
	{"shared subgroups by group items, 2^40 walks", chain(40, true, false, false), false},
	{"chain of 5000, top down", chain(5000, false, false, false), false},
	{"chain of 5000, bottom up", chain(5000, false, false, true), true},
	{"string length -1", withLayer(text(0, 0, 100, rm.StringLen(math.MaxUint64, "abc"))), false},
	{"string length 2^40", withLayer(text(0, 0, 100, rm.StringLen(1<<40, "abc"))), false},
	{"points subblock 0xFFFFFFFF", withLayer(rm.LineItem(layer, item(2),
		rm.LineBody(2, 0, 2, rm.SubLen(5, 0xFFFFFFFF, make([]byte, 14))))), false},
	{"block of 0xFFFFFFFF", withLayer(rm.BlockLen(rm.BlockLineItem, 2, 0xFFFFFFFF, rm.ID(1, layer))), true},
	{"text count 2^64-1", withLayer(rm.Block(rm.BlockRootText, 1, rm.ID(1, rm.CrdtID{}),
		rm.Sub(2, rm.Sub(1, rm.Sub(1, rm.VarUint(math.MaxUint64)))))), false},
	{"invalid UTF-8 text", withLayer(text(-400, 100, 800, rm.String("bad \xff\xfe and \x00 nul"))), false},
	{"NaN point", withLayer(line(layer, 2, 4, 2, rm.Point{X: nan32, Y: 1})), false},
	{"Inf point", withLayer(line(layer, 2, 4, 2, rm.Point{X: 1, Y: inf32})), false},
	{"3e38 point", withLayer(line(layer, 2, 4, 2, rm.Point{X: 3e38, Y: -3e38})), false},
	{"Inf thickness, mechanical pencil", withLayer(line(layer, 2, 13, math.Inf(1), good...)), false},
	{"NaN thickness", withLayer(line(layer, 2, 4, math.NaN(), good...)), false},
	{"NaN text position", withLayer(text(math.NaN(), 0, 100, rm.String("hi"))), false},
	{"Inf text width", withLayer(text(0, 0, inf32, rm.String("hi"))), false},
	{"NaN anchor", withLayer(rm.TreeNode(layer, &nan32)), false},
}

// convert runs Convert in the background and fails the test if it hangs
// or panics
func convert(t *testing.T, data []byte, format Format) ([]byte, error) {
	t.Helper()
	type result struct {
		out []byte
		err error
		bad any
	}
	done := make(chan result, 1)
	go func() {
		var r result
		defer func() {
			r.bad = recover()
			done <- r
		}()
		r.out, r.err = ConvertFromBytes(data, format, nil)
	}()
	select {
	case r := <-done:
		if r.bad != nil {
			t.Fatalf("panic: %v", r.bad)
		}
		return r.out, r.err
	case <-time.After(20 * time.Second):
		t.Fatal("still running after 20s")
		return nil, nil
	}
}

var viewBoxRe = regexp.MustCompile(`viewBox="([^"]*)"`)

func TestCraftedInputs(t *testing.T) {
	if len(crafted[0].data) != 67 {
		t.Fatalf("self-parent file is %d bytes, want 67", len(crafted[0].data))
	}
	for _, c := range crafted {
		for _, format := range formats {
			t.Run(c.name+" "+string(format), func(t *testing.T) {
				out, err := convert(t, c.data, format)
				if (err != nil) != c.wantErr {
					t.Fatalf("error %v, want error %v", err, c.wantErr)
				}
				if err != nil {
					return
				}
				if format == FormatSVG {
					checkSVG(t, string(out))
				} else if !strings.HasPrefix(string(out), "%PDF") {
					t.Fatal("not a PDF")
				}
			})
		}
	}
}

// checkSVG checks an SVG is well formed text with a finite page and a sane
// number of strokes
func checkSVG(t *testing.T, svg string) {
	t.Helper()
	if !utf8.ValidString(svg) || strings.ContainsRune(svg, 0) {
		t.Error("invalid UTF-8 or a NUL")
	}
	m := viewBoxRe.FindStringSubmatch(svg)
	if m == nil {
		t.Fatal("no viewBox")
	}
	for _, f := range strings.Fields(m[1]) {
		v, err := strconv.ParseFloat(f, 64)
		if err != nil || math.Abs(v) > 1e7 {
			t.Errorf("viewBox %q", m[1])
		}
	}
	for _, w := range regexp.MustCompile(`stroke-width:([^;]*);`).FindAllStringSubmatch(svg, -1) {
		v, err := strconv.ParseFloat(w[1], 64)
		if err != nil || v > 1000 {
			t.Errorf("stroke width %q", w[1])
		}
	}
	if n := strings.Count(svg, "<polyline "); n > 2 {
		t.Errorf("%d strokes, want at most two", n)
	}
}
