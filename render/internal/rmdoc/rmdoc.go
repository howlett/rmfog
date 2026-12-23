// Package rmdoc reads a reMarkable document as the server hands it out: an .rmdoc
// archive, a zip of the document's files (<id>.content, <id>.metadata, <id>/<page>.rm,
// and the PDF or EPUB it annotates), into the pages the exporter renders.
package rmdoc

import (
	"archive/zip"
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"path"
	"sort"
	"strings"

	"rmrender/internal/archive"
	"rmrender/internal/exporter"
)

// What one file in the archive, and all of them together, may unpack to: the archive
// comes from tablets and users, and a zip can claim anything.
const (
	maxEntry = 1 << 30
	maxTotal = 4 << 30
)

// Document is what the exporter needs of a document.
type Document struct {
	Name    string // the name the tablet shows
	Type    string // "notebook", "pdf" or "epub"
	Pages   []exporter.Page
	Payload []byte // the PDF or EPUB the pages annotate; nil for a notebook
}

// Written lists the pages with writing on them, counting from 1.
func (d *Document) Written() []int {
	written := []int{}
	for i, page := range d.Pages {
		if page.Data != nil {
			written = append(written, i+1)
		}
	}
	return written
}

// Read reads an .rmdoc archive.  The pages come in the order the content file declares;
// a page it lists without a .rm file is a blank page (the tablet leaves one out for a
// page nobody wrote on), so the pages after it keep their numbers.
func Read(data []byte) (*Document, error) {
	zr, err := zip.NewReader(bytes.NewReader(data), int64(len(data)))
	if err != nil {
		return nil, fmt.Errorf("not an .rmdoc archive: %w", err)
	}
	files := map[string][]byte{}
	total := int64(0)
	for _, f := range zr.File {
		if f.FileInfo().IsDir() {
			continue
		}
		body, err := unpack(f, &total)
		if err != nil {
			return nil, err
		}
		files[f.Name] = body
	}

	doc := &Document{Type: "notebook"}
	var content archive.Content
	pageFiles := map[string][]byte{}
	for name, body := range files {
		top := !strings.Contains(name, "/")
		switch {
		case top && strings.HasSuffix(name, ".content"):
			if err := json.Unmarshal(body, &content); err != nil {
				return nil, fmt.Errorf("the content file: %w", err)
			}
		case top && strings.HasSuffix(name, ".metadata"):
			var meta struct {
				VisibleName string `json:"visibleName"`
			}
			if json.Unmarshal(body, &meta) == nil {
				doc.Name = meta.VisibleName
			}
		case top && (strings.HasSuffix(name, ".pdf") || strings.HasSuffix(name, ".epub")):
			doc.Payload = body
		case strings.HasSuffix(name, ".rm"):
			pageFiles[strings.TrimSuffix(path.Base(name), ".rm")] = body
		}
	}
	content.NormalizePages()
	if content.FileType != "" {
		doc.Type = content.FileType
	}

	declared := content.Pages
	if len(declared) == 0 {
		// no page list to go by: the page files in name order
		for id := range pageFiles {
			declared = append(declared, id)
		}
		sort.Strings(declared)
	}
	landscape := strings.EqualFold(strings.TrimSpace(content.Orientation), "landscape")
	for index, id := range declared {
		page := exporter.Page{Landscape: landscape}
		if index < len(content.PageTemplates) {
			page.Template = content.PageTemplates[index]
		}
		if body, ok := pageFiles[id]; ok {
			version, err := exporter.DetectRmVersionFromBytes(body)
			if err != nil {
				// an unknown page format: rendered as v5, as the server does
				version = exporter.VersionV5
			}
			page.Data = body
			page.Version = version
		}
		doc.Pages = append(doc.Pages, page)
	}
	return doc, nil
}

func unpack(f *zip.File, total *int64) ([]byte, error) {
	r, err := f.Open()
	if err != nil {
		return nil, fmt.Errorf("%s: %w", f.Name, err)
	}
	defer r.Close()
	body, err := io.ReadAll(io.LimitReader(r, maxEntry+1))
	if err != nil {
		return nil, fmt.Errorf("%s: %w", f.Name, err)
	}
	*total += int64(len(body))
	if len(body) > maxEntry || *total > maxTotal {
		return nil, fmt.Errorf("%s: the archive unpacks to more than it may", f.Name)
	}
	return body, nil
}
