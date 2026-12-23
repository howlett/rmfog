// Package docs talks to the document service: the program beside the server that
// renders documents to PDF, reads their handwriting and indexes their text, so that no
// parser of what tablets and users send runs inside the server.  The server hands it a
// document as an .rmdoc archive (the document's raw files, as ExportRmDoc writes them) and
// asks it for PDFs and searches.  RM_DOCS_URL says where it is; without it, documents
// cannot be shown as PDF and nothing is searched.
package docs

import (
	"bytes"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"time"
)

// URL is the document service's address, from RM_DOCS_URL.
var URL = os.Getenv("RM_DOCS_URL")

// ErrNotSet is returned when RM_DOCS_URL is not set.
var ErrNotSet = fmt.Errorf("documents are shown as PDF by the document service: set RM_DOCS_URL")

// rendering a long document can take a while; a search, a status or a list does not
var (
	slow = &http.Client{Timeout: 10 * time.Minute}
	fast = &http.Client{Timeout: 30 * time.Second}
)

// Render asks for a document as PDF: the searchable copy if the service has read this
// version, else a plain rendering.  rmdoc is the document's .rmdoc archive.
func Render(uid, docid string, rmdoc io.Reader) (io.ReadCloser, error) {
	if URL == "" {
		return nil, ErrNotSet
	}
	// the archive comes as it is zipped, with no length; the service reads a body of a
	// known length, so send it whole
	archive, err := io.ReadAll(rmdoc)
	if err != nil {
		return nil, err
	}
	q := url.Values{"user": {uid}, "doc": {docid}}
	resp, err := slow.Post(URL+"/render?"+q.Encode(), "application/zip", bytes.NewReader(archive))
	if err != nil {
		return nil, err
	}
	if resp.StatusCode != http.StatusOK {
		defer resp.Body.Close()
		message, _ := io.ReadAll(io.LimitReader(resp.Body, 500))
		return nil, fmt.Errorf("the document service: %s: %s", resp.Status, bytes.TrimSpace(message))
	}
	return resp.Body, nil
}

// Get fetches a JSON answer from the service (a search, the list of documents it has
// read, its status) as it comes, for the caller to pass on or decode.
func Get(path string, q url.Values) (*http.Response, error) {
	if URL == "" {
		return nil, ErrNotSet
	}
	return fast.Get(URL + path + "?" + q.Encode())
}

// Post sends the service a body: a document to read (/doc) or the list of a user's
// documents (/prune).
func Post(path string, q url.Values, ctype string, body []byte) error {
	if URL == "" {
		return ErrNotSet
	}
	resp, err := slow.Post(URL+path+"?"+q.Encode(), ctype, bytes.NewReader(body))
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	_, _ = io.Copy(io.Discard, resp.Body)
	if resp.StatusCode >= http.StatusBadRequest {
		return fmt.Errorf("the document service: %s%s: %s", URL, path, resp.Status)
	}
	return nil
}
