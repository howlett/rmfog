package parser

import (
	"bytes"
	"io"
	"math"
	"os"
	"runtime"
	"strings"
	"testing"
	"time"

	rm "github.com/joagonca/rmc-go/internal/rmbytes"
)

var (
	layer = rm.CrdtID{Part1: 0, Part2: 11}
	other = rm.CrdtID{Part1: 0, Part2: 12}
	// A node ID of two varuint bytes: with the original HasSubblock the
	// group item linking it was seen, so such a layer was drawn twice
	bigLayer = rm.CrdtID{Part1: 1, Part2: 200}
)

func item(n uint64) rm.CrdtID {
	return rm.CrdtID{Part1: 1, Part2: 1000 + n}
}

func node(t *testing.T, tree *SceneTree, id rm.CrdtID) *Group {
	t.Helper()
	g := tree.Nodes[CrdtID{Part1: uint(id.Part1), Part2: id.Part2}]
	if g == nil {
		t.Fatalf("node %v missing", id)
	}
	return g
}

func parse(t *testing.T, data []byte) *SceneTree {
	t.Helper()
	tree, err := ReadSceneTree(bytes.NewReader(data))
	if err != nil {
		t.Fatalf("ReadSceneTree: %v", err)
	}
	return tree
}

// groups counts the groups under g, refusing to count a group twice
func groups(t *testing.T, g *Group, seen map[*Group]bool) int {
	t.Helper()
	if seen[g] {
		t.Fatalf("group %v reached twice", g.NodeID)
	}
	seen[g] = true
	n := 1
	for _, it := range g.Children.Items {
		if child, ok := it.Value.(*Group); ok {
			n += groups(t, child, seen)
		}
	}
	return n
}

// lines counts the strokes under g
func lines(g *Group) int {
	n := 0
	for _, it := range g.Children.Items {
		switch v := it.Value.(type) {
		case *Group:
			n += lines(v)
		case *Line:
			n++
		}
	}
	return n
}

// blockError runs the parser over the blocks of data up to block n and
// returns the error of that one, which ReadSceneTree drops
func blockError(t *testing.T, data []byte, n int) error {
	t.Helper()
	reader := NewTaggedBlockReader(bytes.NewReader(data))
	if err := reader.ReadHeader(); err != nil {
		t.Fatal(err)
	}
	tree := NewSceneTree()
	for i := 0; ; i++ {
		info, err := reader.ReadBlock()
		if err != nil {
			t.Fatal(err)
		}
		err = tree.processBlock(reader, info)
		if i == n {
			return err
		}
		if err := reader.EndBlock(); err != nil {
			t.Fatal(err)
		}
	}
}

// allocated runs f and returns how many bytes it allocated
func allocated(f func()) uint64 {
	var before, after runtime.MemStats
	runtime.ReadMemStats(&before)
	f()
	runtime.ReadMemStats(&after)
	return after.TotalAlloc - before.TotalAlloc
}

func stroke(parent rm.CrdtID, n uint64) []byte {
	return rm.LineItem(parent, item(n), rm.LineBody(2, 0, 2,
		rm.Points(rm.Point{X: 10, Y: 20, Width: 8, Pressure: 100},
			rm.Point{X: 30, Y: 40, Width: 8, Pressure: 100})))
}

// The review's 67-byte file: one scene tree block making the root its own
// parent.  The original linked it and recursed until the stack overflowed.
func TestSelfParentTree(t *testing.T) {
	data := rm.File(rm.SceneTree(rm.Root, rm.Root))
	if len(data) != 67 {
		t.Fatalf("file is %d bytes, want 67", len(data))
	}
	tree := parse(t, data)
	if n := len(tree.Root.Children.Items); n != 0 {
		t.Fatalf("root has %d children, want none", n)
	}

	// The same loop through a group item is refused
	tree = parse(t, rm.File(rm.GroupItem(rm.Root, item(1), rm.Root)))
	if n := len(tree.Root.Children.Items); n != 0 {
		t.Fatalf("root has %d children, want none", n)
	}
}

func TestGroupLoopRefused(t *testing.T) {
	// layer under other, then other under layer: a loop of two
	tree := parse(t, rm.File(
		rm.GroupItem(other, item(1), layer),
		rm.GroupItem(layer, item(2), other),
		rm.GroupItem(rm.Root, item(3), other),
	))
	if n := len(node(t, tree, layer).Children.Items); n != 0 {
		t.Fatalf("layer has %d children, want none", n)
	}
	if n := groups(t, tree.Root, map[*Group]bool{}); n != 3 {
		t.Fatalf("%d groups under the root, want 3", n)
	}

	a, b := NewEmptyGroup(CrdtID{0, 20}), NewEmptyGroup(CrdtID{0, 21})
	if err := linkGroup(a, a, CrdtSequenceItem{}); err == nil {
		t.Fatal("linked a group under itself")
	}
	if err := linkGroup(a, b, CrdtSequenceItem{}); err != nil {
		t.Fatal(err)
	}
	if err := linkGroup(b, a, CrdtSequenceItem{}); err == nil {
		t.Fatal("linked a group under its child")
	}
}

func TestSameChildTwiceRefused(t *testing.T) {
	tree := parse(t, rm.File(
		rm.SceneTree(layer, rm.Root),
		rm.GroupItem(rm.Root, item(1), layer),
		rm.GroupItem(rm.Root, item(2), layer),
		rm.GroupItem(other, item(3), layer),
		stroke(layer, 4),
	))
	if n := len(tree.Root.Children.Items); n != 1 {
		t.Fatalf("root has %d children, want 1", n)
	}
	if n := len(node(t, tree, other).Children.Items); n != 0 {
		t.Fatalf("other has %d children, want none", n)
	}
	if n := lines(tree.Root); n != 1 {
		t.Fatalf("%d strokes reachable, want 1", n)
	}
}

// Each layer is linked by its group item alone, so it is drawn once: the
// scene tree block no longer links it too.
func TestLayerLinkedOnce(t *testing.T) {
	for _, id := range []rm.CrdtID{layer, bigLayer} {
		tree := parse(t, rm.File(
			rm.SceneTree(id, rm.Root),
			rm.TreeNode(id, nil),
			rm.GroupItem(rm.Root, item(1), id),
			stroke(id, 2),
		))
		if n := len(tree.Root.Children.Items); n != 1 {
			t.Fatalf("layer %v: root has %d children, want 1", id, n)
		}
		if n := lines(tree.Root); n != 1 {
			t.Fatalf("layer %v: %d strokes reachable, want 1", id, n)
		}
	}
}

// The review's shared subgroups: each level lists the next twice, so a
// walk of the original visited the last level 2^40 times.
func TestSharedSubgroupsLinkedOnce(t *testing.T) {
	const levels = 40
	var blocks [][]byte
	prev := rm.Root
	for i := uint64(0); i < levels; i++ {
		next := rm.CrdtID{Part1: 2, Part2: 100 + i}
		blocks = append(blocks,
			rm.GroupItem(prev, item(2*i), next),
			rm.GroupItem(prev, item(2*i+1), next))
		prev = next
	}
	blocks = append(blocks, stroke(prev, 999))

	tree := parse(t, rm.File(blocks...))
	if n := groups(t, tree.Root, map[*Group]bool{}); n != levels+1 {
		t.Fatalf("%d groups under the root, want %d", n, levels+1)
	}
	if n := lines(tree.Root); n != 1 {
		t.Fatalf("%d strokes reachable, want 1", n)
	}
}

func chain(n int, bottomUp bool) []byte {
	var blocks [][]byte
	for i := 0; i < n; i++ {
		parent := rm.CrdtID{Part1: 2, Part2: uint64(i)}
		if i == 0 {
			parent = rm.Root
		}
		child := rm.CrdtID{Part1: 2, Part2: uint64(i + 1)}
		blocks = append(blocks, rm.GroupItem(parent, item(uint64(i)), child))
	}
	if bottomUp {
		for i, j := 0, len(blocks)-1; i < j; i, j = i+1, j-1 {
			blocks[i], blocks[j] = blocks[j], blocks[i]
		}
	}
	return rm.File(blocks...)
}

func depth(g *Group) int {
	d := 0
	for _, it := range g.Children.Items {
		if child, ok := it.Value.(*Group); ok {
			d = max(d, 1+depth(child))
		}
	}
	return d
}

// A chain linked from the top stops at MaxTreeDepth.  Linked from the
// bottom each link is short when made, so the parser takes it and the
// walks of the exporters refuse it (see the export tests).
func TestDeepChain(t *testing.T) {
	tree := parse(t, chain(1000, false))
	if d := depth(tree.Root); d != MaxTreeDepth {
		t.Fatalf("depth %d, want %d", d, MaxTreeDepth)
	}
	tree = parse(t, chain(1000, true))
	if d := depth(tree.Root); d != 1000 {
		t.Fatalf("depth %d, want 1000", d)
	}
}

// Every length from the file is checked against the bytes left in its
// block: -1 used to panic in make, 2^40 to fail the allocation.
func TestStringLengths(t *testing.T) {
	for _, n := range []uint64{math.MaxUint64, 1 << 40, 1 << 31, 1000} {
		// The layer label's block comes after the scene tree block
		files := map[string][]byte{
			"text item": rm.File(rm.RootText(0, 0, 100,
				rm.TextItem(item(1), rm.StringLen(n, "abc")))),
			"layer label": rm.File(rm.SceneTree(layer, rm.Root),
				rm.Block(rm.BlockTreeNode, 2, rm.ID(1, layer),
					rm.Sub(2, rm.ID(1, rm.CrdtID{}), rm.Sub(2, rm.StringLen(n, "abc"))))),
		}
		for name, data := range files {
			block := 0
			if name == "layer label" {
				block = 1
			}
			err := blockError(t, data, block)
			if err == nil || !strings.Contains(err.Error(), "bytes left") {
				t.Errorf("%s of length %d: got %v, want a length error", name, n, err)
			}
			var tree *SceneTree
			if a := allocated(func() { tree = parse(t, data) }); a > 1<<20 {
				t.Errorf("%s of length %d: allocated %d bytes", name, n, a)
			}
			if tree.RootText != nil {
				t.Errorf("%s of length %d: text kept", name, n)
			}
		}
	}
}

// The review's points subblock claiming 0xFFFFFFFF bytes asked for 306M
// points before reading one.
func TestPointsSubblockLength(t *testing.T) {
	for _, n := range []uint32{0xFFFFFFFF, 1 << 31, 14 * 1000} {
		body := rm.LineBody(2, 0, 2, rm.SubLen(5, n, make([]byte, 14)))
		data := rm.File(rm.LineItem(rm.Root, item(1), body))

		err := blockError(t, data, 0)
		if err == nil || !strings.Contains(err.Error(), "bytes left") {
			t.Errorf("points subblock of %d: got %v, want a length error", n, err)
		}
		var tree *SceneTree
		if a := allocated(func() { tree = parse(t, data) }); a > 1<<20 {
			t.Errorf("points subblock of %d: allocated %d bytes", n, a)
		}
		if lines(tree.Root) != 0 {
			t.Errorf("points subblock of %d: stroke kept", n)
		}
	}
}

// A block claiming more bytes than the file has is refused before any
// length inside it is believed.
func TestBlockLongerThanFile(t *testing.T) {
	data := rm.File(rm.BlockLen(rm.BlockLineItem, 2, 0xFFFFFFFF,
		rm.ID(1, rm.Root), rm.ID(2, item(1)), rm.ID(3, rm.CrdtID{}), rm.ID(4, rm.CrdtID{}),
		rm.Uint32(5, 0), rm.SubLen(6, 0x7FFFFFFF, []byte{3}, rm.LineBody(2, 0, 2,
			rm.SubLen(5, 0x7FFFFFF0, make([]byte, 14))))))
	var err error
	if a := allocated(func() { _, err = ReadSceneTree(bytes.NewReader(data)) }); a > 1<<20 {
		t.Errorf("allocated %d bytes", a)
	}
	if err == nil {
		t.Fatal("a block longer than the file was read")
	}
}

func TestCountsBeyondBlock(t *testing.T) {
	huge := rm.VarUint(math.MaxUint64)
	files := map[string][]byte{
		"text items": rm.File(rm.Block(rm.BlockRootText, 1, rm.ID(1, rm.CrdtID{}),
			rm.Sub(2, rm.Sub(1, rm.Sub(1, huge))))),
		"formats": rm.File(rm.Block(rm.BlockRootText, 1, rm.ID(1, rm.CrdtID{}),
			rm.Sub(2, rm.Sub(1, rm.Sub(1, rm.VarUint(0))), rm.Sub(2, rm.Sub(1, huge))))),
	}
	for name, data := range files {
		err := blockError(t, data, 0)
		if err == nil || !strings.Contains(err.Error(), "bytes left") {
			t.Errorf("%s: got %v, want a length error", name, err)
		}
	}
}

func TestBadCoordinatesRefused(t *testing.T) {
	inf := float32(math.Inf(1))
	nan := float32(math.NaN())
	for _, v := range []float32{nan, inf, -inf, 3e38, 2e6} {
		body := rm.LineBody(2, 0, 2, rm.Points(rm.Point{X: 1, Y: 1}, rm.Point{X: v, Y: 5}))
		bodyY := rm.LineBody(2, 0, 2, rm.Points(rm.Point{X: 1, Y: v}))
		tree := parse(t, rm.File(
			rm.LineItem(rm.Root, item(1), body),
			rm.LineItem(rm.Root, item(2), bodyY),
			stroke(rm.Root, 3),
		))
		if n := lines(tree.Root); n != 1 {
			t.Errorf("coordinate %v: %d strokes kept, want only the good one", v, n)
		}
	}

	for _, v := range []float64{math.NaN(), math.Inf(-1), 1e300} {
		tree := parse(t, rm.File(rm.RootText(v, 0, 100, rm.TextItem(item(1), rm.String("hi")))))
		if tree.RootText != nil {
			t.Errorf("text at x %v kept", v)
		}
		tree = parse(t, rm.File(rm.RootText(0, 0, float32(v), rm.TextItem(item(1), rm.String("hi")))))
		if tree.RootText != nil {
			t.Errorf("text %v wide kept", v)
		}
	}

	for _, v := range []float32{nan, inf, 3e38} {
		tree := parse(t, rm.File(rm.SceneTree(layer, rm.Root), rm.TreeNode(layer, &v)))
		if node(t, tree, layer).AnchorOriginX != nil {
			t.Errorf("anchor origin %v kept", v)
		}
	}
	good := float32(-468)
	tree := parse(t, rm.File(rm.SceneTree(layer, rm.Root), rm.TreeNode(layer, &good)))
	if a := node(t, tree, layer).AnchorOriginX; a == nil || a.Value != good {
		t.Errorf("anchor origin %v lost", good)
	}
}

func TestThicknessClamped(t *testing.T) {
	cases := map[float64]float64{
		math.NaN():   0,
		math.Inf(1):  MaxThicknessScale,
		math.Inf(-1): 0,
		-1:           0,
		1e300:        MaxThicknessScale,
		1.875:        1.875,
	}
	for in, want := range cases {
		body := rm.LineBody(13, 0, in, rm.Points(rm.Point{X: 1, Y: 1}))
		tree := parse(t, rm.File(rm.LineItem(rm.Root, item(1), body)))
		line := tree.Root.Children.Items[0].Value.(*Line)
		if line.ThicknessScale != want {
			t.Errorf("thickness %v read as %v, want %v", in, line.ThicknessScale, want)
		}
	}
}

// Version 1 points store speed, direction, width and pressure as floats;
// whatever they hold, the integers made from them stay in range.
func TestVersion1PointFloats(t *testing.T) {
	var pts []byte
	for _, v := range []float32{float32(math.NaN()), float32(math.Inf(1)), -5, 3e38} {
		for _, f := range []float32{1, 2, v, v, v, v} {
			pts = append(pts, rm.RawFloat32(f)...)
		}
	}
	body := rm.LineBody(2, 0, 2, rm.Sub(5, pts))
	data := rm.File(rm.Block(rm.BlockLineItem, 1,
		rm.ID(1, rm.Root), rm.ID(2, item(1)), rm.ID(3, rm.CrdtID{}), rm.ID(4, rm.CrdtID{}),
		rm.Uint32(5, 0), rm.Sub(6, []byte{3}, body)))
	tree := parse(t, data)
	line := tree.Root.Children.Items[0].Value.(*Line)
	want := []Point{
		{X: 1, Y: 2},
		{X: 1, Y: 2, Speed: math.MaxUint16, Direction: math.MaxUint8, Width: math.MaxUint16, Pressure: math.MaxUint8},
		{X: 1, Y: 2},
		{X: 1, Y: 2, Speed: math.MaxUint16, Direction: math.MaxUint8, Width: math.MaxUint16, Pressure: math.MaxUint8},
	}
	for i, p := range line.Points {
		if p != want[i] {
			t.Errorf("point %d is %+v, want %+v", i, p, want[i])
		}
	}
}

// The library prints nothing, not for a block it drops nor for extra
// bytes in a points subblock.
func TestNothingPrinted(t *testing.T) {
	r, w, err := os.Pipe()
	if err != nil {
		t.Fatal(err)
	}
	stdout := os.Stdout
	os.Stdout = w
	defer func() { os.Stdout = stdout }()

	data := rm.File(
		rm.LineItem(rm.Root, item(1), rm.LineBody(2, 0, 2, rm.SubLen(5, 0xFFFFFFFF))),
		rm.LineItem(rm.Root, item(2), rm.LineBody(2, 0, 2,
			rm.Sub(5, make([]byte, 14+5)))),
	)
	tree := parse(t, data)
	os.Stdout = stdout
	w.Close()
	out, _ := io.ReadAll(r)
	if len(out) != 0 {
		t.Errorf("printed %q", out)
	}
	if n := lines(tree.Root); n != 1 {
		t.Errorf("%d strokes, want the one with extra bytes", n)
	}
}

// oldStyleAndStart is the paragraph search of the original, which went
// through all items for every line
func oldStyleAndStart(itemStarts []struct {
	itemID CrdtID
	start  int
}, fullText string, charPos int) (CrdtID, bool, CrdtID) {
	var styleID, startID CrdtID
	styleFound, startFound := false, false
	styleCharPos := charPos - 1
	for j, is := range itemStarts {
		itemEnd := len(fullText)
		if j+1 < len(itemStarts) {
			itemEnd = itemStarts[j+1].start
		}
		if !styleFound && is.start <= styleCharPos && styleCharPos < itemEnd {
			styleID = CrdtID{is.itemID.Part1, is.itemID.Part2 + uint64(styleCharPos-is.start)}
			styleFound = true
		}
		if !startFound && is.start <= charPos && charPos < itemEnd {
			startID = CrdtID{is.itemID.Part1, is.itemID.Part2 + uint64(charPos-is.start)}
			startFound = true
		}
		if styleFound && startFound {
			break
		}
	}
	return styleID, styleFound, startID
}

// oldBuildTextDocument is the original BuildTextDocument
func oldBuildTextDocument(text *Text) []Paragraph {
	var all strings.Builder
	var itemStarts []struct {
		itemID CrdtID
		start  int
	}
	for _, it := range text.Items.Items {
		if s, ok := it.Value.(string); ok && it.DeletedLength == 0 {
			itemStarts = append(itemStarts, struct {
				itemID CrdtID
				start  int
			}{it.ItemID, all.Len()})
			all.WriteString(s)
		}
	}
	fullText := all.String()
	if fullText == "" {
		return []Paragraph{}
	}
	var paras []Paragraph
	charPos := 0
	for i, line := range strings.Split(fullText, "\n") {
		var styleID, startID CrdtID
		styleFound := false
		if i == 0 {
			startID, styleID, styleFound = itemStarts[0].itemID, itemStarts[0].itemID, true
		} else {
			styleID, styleFound, startID = oldStyleAndStart(itemStarts, fullText, charPos)
		}
		style := StylePlain
		if v, ok := text.Styles[styleID]; ok && styleFound {
			style = v.Value
		}
		paras = append(paras, Paragraph{Text: line, Style: style, StartID: startID})
		charPos += len(line) + 1
	}
	return paras
}

// The one-pass layout gives the same paragraphs as the original search
func TestTextLayoutMatchesOriginal(t *testing.T) {
	pieces := []string{"", "a", "\n", "ab\n", "\ncd", "é\n", "x\n\ny", "\n\n", "longer piece"}
	seed := uint64(1)
	for round := 0; round < 500; round++ {
		text := &Text{Items: NewCrdtSequence(), Styles: map[CrdtID]LwwValue[ParagraphStyle]{}}
		id := uint64(10)
		for k := 0; k < 1+round%13; k++ {
			seed = seed*6364136223846793005 + 1442695040888963407
			s := pieces[(seed>>33)%uint64(len(pieces))]
			deleted := uint32(0)
			if (seed>>40)%7 == 0 {
				deleted = 1
			}
			text.Items.Add(CrdtSequenceItem{ItemID: CrdtID{1, id}, DeletedLength: deleted, Value: s})
			id += uint64(len(s)) + 3
		}
		for p := uint64(0); p < id; p += 2 {
			text.Styles[CrdtID{1, p}] = LwwValue[ParagraphStyle]{Value: ParagraphStyle(p % 11)}
		}

		doc, err := BuildTextDocument(text)
		if err != nil {
			t.Fatal(err)
		}
		want := oldBuildTextDocument(text)
		if len(doc.Paragraphs) != len(want) {
			t.Fatalf("round %d: %d paragraphs, want %d", round, len(doc.Paragraphs), len(want))
		}
		for i := range want {
			if doc.Paragraphs[i] != want[i] {
				t.Fatalf("round %d paragraph %d: %+v, want %+v", round, i, doc.Paragraphs[i], want[i])
			}
		}
	}
}

// 200,000 lines in as many items took the original 2e10 steps
func TestTextLayoutLinear(t *testing.T) {
	text := &Text{Items: NewCrdtSequence()}
	for i := uint64(0); i < 200000; i++ {
		text.Items.Add(CrdtSequenceItem{ItemID: CrdtID{1, 2 * i}, Value: "x\n"})
	}
	start := time.Now()
	doc, err := BuildTextDocument(text)
	if err != nil {
		t.Fatal(err)
	}
	if len(doc.Paragraphs) != 200001 {
		t.Fatalf("%d paragraphs", len(doc.Paragraphs))
	}
	if d := time.Since(start); d > 5*time.Second {
		t.Fatalf("took %v", d)
	}
}
