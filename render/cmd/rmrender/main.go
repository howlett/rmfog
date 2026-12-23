// rmrender renders a reMarkable document to PDF outside the server: an .rmdoc archive
// (as the server hands a document out) on standard input, the PDF on standard output.
// Notebooks are drawn page by page; a PDF or EPUB gets its pages' writing laid over it.
//
//	rmrender [-templates DIR] < document.rmdoc > document.pdf
//	rmrender -info < document.rmdoc      name, type, pages and the pages written on, as JSON
//
// It reads what tablets and users send through parsers that can crash or run away:
// run it as a process of its own, with a time and a memory limit, so that a bad
// document costs this run and nothing else.
package main

import (
	"bytes"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"os"

	"rmrender/internal/exporter"
	"rmrender/internal/rmdoc"
	"rmrender/internal/templates"
)

// the largest archive read from standard input
const maxArchive = 2 << 30

func main() {
	templatesDir := flag.String("templates", "", "the folder of page templates (the server's RM_TEMPLATES_DIR)")
	info := flag.Bool("info", false, "print the document's name, type and pages as JSON instead of rendering it")
	flag.Parse()

	data, err := io.ReadAll(io.LimitReader(os.Stdin, maxArchive+1))
	if err != nil {
		fail(err)
	}
	if len(data) > maxArchive {
		fail(fmt.Errorf("the archive is over %d bytes", maxArchive))
	}
	doc, err := rmdoc.Read(data)
	if err != nil {
		fail(err)
	}

	if *info {
		err := json.NewEncoder(os.Stdout).Encode(map[string]any{
			"name": doc.Name, "type": doc.Type, "pages": len(doc.Pages), "written": doc.Written(),
		})
		if err != nil {
			fail(err)
		}
		return
	}

	var payload io.ReadSeeker
	if doc.Payload != nil {
		payload = bytes.NewReader(doc.Payload)
	}
	var out bytes.Buffer
	if err := exporter.RenderPages(doc.Pages, payload, templates.NewStore(*templatesDir), &out); err != nil {
		fail(err)
	}
	if _, err := os.Stdout.Write(out.Bytes()); err != nil {
		fail(err)
	}
}

func fail(err error) {
	fmt.Fprintln(os.Stderr, "rmrender:", err)
	os.Exit(1)
}
