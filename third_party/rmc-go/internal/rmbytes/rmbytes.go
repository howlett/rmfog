// Package rmbytes builds reMarkable v6 .rm files byte by byte, so that
// tests can make the crafted inputs the parser has to survive.  It only
// writes what the parser reads, in the order it reads it.
package rmbytes

import (
	"bytes"
	"encoding/binary"
	"math"
)

// Header starts every v6 file
const Header = "reMarkable .lines file, version=6          "

// Tag types
const (
	TagID      = 0xF
	TagLength4 = 0xC
	TagByte8   = 0x8
	TagByte4   = 0x4
	TagByte1   = 0x1
)

// Block types
const (
	BlockSceneTree = 0x01
	BlockTreeNode  = 0x02
	BlockGroupItem = 0x04
	BlockLineItem  = 0x05
	BlockRootText  = 0x07
)

// CrdtID is a CRDT ID as the file stores it
type CrdtID struct {
	Part1 uint8
	Part2 uint64
}

// Root is the ID of the scene tree's root group
var Root = CrdtID{0, 1}

// Point is a point of a stroke, in the version 2 layout
type Point struct {
	X, Y     float32
	Speed    uint16
	Width    uint16
	Dir      uint8
	Pressure uint8
}

func join(parts [][]byte) []byte {
	return bytes.Join(parts, nil)
}

// VarUint encodes x as a varuint
func VarUint(x uint64) []byte {
	return binary.AppendUvarint(nil, x)
}

// Tag encodes the tag of field index with type typ
func Tag(index int, typ byte) []byte {
	return VarUint(uint64(index)<<4 | uint64(typ))
}

// RawID is a CRDT ID without a tag
func RawID(id CrdtID) []byte {
	return append([]byte{id.Part1}, VarUint(id.Part2)...)
}

// ID is a tagged CRDT ID
func ID(index int, id CrdtID) []byte {
	return append(Tag(index, TagID), RawID(id)...)
}

// Bool is a tagged bool
func Bool(index int, v bool) []byte {
	b := byte(0)
	if v {
		b = 1
	}
	return append(Tag(index, TagByte1), b)
}

// Byte is a tagged byte
func Byte(index int, v uint8) []byte {
	return append(Tag(index, TagByte1), v)
}

// Uint32 is a tagged 4-byte integer
func Uint32(index int, v uint32) []byte {
	return binary.LittleEndian.AppendUint32(Tag(index, TagByte4), v)
}

// Float32 is a tagged 4-byte float
func Float32(index int, v float32) []byte {
	return binary.LittleEndian.AppendUint32(Tag(index, TagByte4), math.Float32bits(v))
}

// Float64 is a tagged 8-byte float
func Float64(index int, v float64) []byte {
	return binary.LittleEndian.AppendUint64(Tag(index, TagByte8), math.Float64bits(v))
}

// RawFloat32 is a 4-byte float without a tag
func RawFloat32(v float32) []byte {
	return binary.LittleEndian.AppendUint32(nil, math.Float32bits(v))
}

// RawFloat64 is an 8-byte float without a tag
func RawFloat64(v float64) []byte {
	return binary.LittleEndian.AppendUint64(nil, math.Float64bits(v))
}

// SubLen is a subblock header claiming n bytes, followed by body
func SubLen(index int, n uint32, body ...[]byte) []byte {
	head := binary.LittleEndian.AppendUint32(Tag(index, TagLength4), n)
	return append(head, join(body)...)
}

// Sub is a subblock holding body
func Sub(index int, body ...[]byte) []byte {
	b := join(body)
	return SubLen(index, uint32(len(b)), b)
}

// StringLen is a string as a text item stores it, with a claimed length
func StringLen(n uint64, s string) []byte {
	return append(append(VarUint(n), 1), s...)
}

// String is a string as a text item stores it
func String(s string) []byte {
	return StringLen(uint64(len(s)), s)
}

// BlockLen is a top-level block header claiming n bytes, then body
func BlockLen(typ, version uint8, n uint32, body ...[]byte) []byte {
	head := binary.LittleEndian.AppendUint32(nil, n)
	head = append(head, 0, version, version, typ)
	return append(head, join(body)...)
}

// Block is a top-level block holding body
func Block(typ, version uint8, body ...[]byte) []byte {
	b := join(body)
	return BlockLen(typ, version, uint32(len(b)), b)
}

// File is a whole .rm file
func File(blocks ...[]byte) []byte {
	return append([]byte(Header), join(blocks)...)
}

// SceneTree is the block that creates node tree with parent as its parent
func SceneTree(tree, parent CrdtID) []byte {
	return Block(BlockSceneTree, 1,
		ID(1, tree), ID(2, CrdtID{}), Bool(3, true), Sub(4, ID(1, parent)))
}

// TreeNode is the block that names a node and, if anchorX is not nil,
// anchors it at anchorX
func TreeNode(node CrdtID, anchorX *float32) []byte {
	b := join([][]byte{
		ID(1, node),
		Sub(2, ID(1, CrdtID{}), Sub(2, String("Layer"))),
		Sub(3, ID(1, CrdtID{}), Bool(2, true)),
	})
	if anchorX != nil {
		b = join([][]byte{b,
			Sub(7, ID(1, CrdtID{}), ID(2, CrdtID{0, 281474976710655})),
			Sub(8, ID(1, CrdtID{}), Byte(2, 2)),
			Sub(9, ID(1, CrdtID{}), Float32(2, 0)),
			Sub(10, ID(1, CrdtID{}), Float32(2, *anchorX)),
		})
	}
	return Block(BlockTreeNode, 2, b)
}

// GroupItem is the block that links node under parent as item
func GroupItem(parent, item, node CrdtID) []byte {
	return Block(BlockGroupItem, 1,
		ID(1, parent), ID(2, item), ID(3, CrdtID{}), ID(4, CrdtID{}), Uint32(5, 0),
		Sub(6, []byte{0x02}, ID(2, node)))
}

// LineBody is a stroke as the line item block stores it, its points
// subblock given whole so tests can make it lie
func LineBody(tool, color uint32, thickness float64, points []byte) []byte {
	return join([][]byte{
		Uint32(1, tool), Uint32(2, color), Float64(3, thickness), Float32(4, 0),
		points,
		ID(6, CrdtID{}),
	})
}

// Points is the points subblock holding points
func Points(points ...Point) []byte {
	var b []byte
	for _, p := range points {
		b = binary.LittleEndian.AppendUint32(b, math.Float32bits(p.X))
		b = binary.LittleEndian.AppendUint32(b, math.Float32bits(p.Y))
		b = binary.LittleEndian.AppendUint16(b, p.Speed)
		b = binary.LittleEndian.AppendUint16(b, p.Width)
		b = append(b, p.Dir, p.Pressure)
	}
	return Sub(5, b)
}

// LineItem is the block that adds a stroke with body under parent
func LineItem(parent, item CrdtID, body []byte) []byte {
	return Block(BlockLineItem, 2,
		ID(1, parent), ID(2, item), ID(3, CrdtID{}), ID(4, CrdtID{}), Uint32(5, 0),
		Sub(6, []byte{0x03}, body))
}

// TextItem is one item of the root text, its string given whole so tests
// can make it lie
func TextItem(item CrdtID, str []byte) []byte {
	return Sub(0, ID(2, item), ID(3, CrdtID{}), ID(4, CrdtID{}), Uint32(5, 0), Sub(6, str))
}

// RootText is the root text block with items, at x, y and width wide
func RootText(x, y float64, width float32, items ...[]byte) []byte {
	return Block(BlockRootText, 1,
		ID(1, CrdtID{}),
		Sub(2,
			Sub(1, Sub(1, VarUint(uint64(len(items))), join(items))),
			Sub(2, Sub(1, VarUint(0)))),
		Sub(3, RawFloat64(x), RawFloat64(y)),
		Float32(4, width))
}
