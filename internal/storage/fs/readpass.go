package fs

import (
	"encoding/json"
	"io"
	"net/url"
	"sort"
	"time"

	"github.com/ddvk/rmfakecloud/internal/common"
	"github.com/ddvk/rmfakecloud/internal/docs"
	"github.com/ddvk/rmfakecloud/internal/storage/models"
	log "github.com/sirupsen/logrus"
)

// how often every user's documents are checked against what the document service has read
const readPass = 5 * time.Minute

// inSkippedFolder reports whether the folder a document is directly in is switched off;
// "root" is My Files.
func inSkippedFolder(doc *models.HashDoc, skip map[string]bool) bool {
	if doc.MetadataFile.Parent == "" {
		return skip["root"]
	}
	return skip[doc.MetadataFile.Parent]
}

// ReadForSearch sends every user's documents to the document service, which renders
// them, reads their handwriting and indexes their text for the web page's search.  Every
// few minutes it sends, as .rmdoc archives, the documents whose version the service has
// not read, newest first and one at a time: the service reads with a vision model, tens
// of seconds a page.  It never returns.
func (fs *FileSystemStorage) ReadForSearch() {
	time.Sleep(time.Minute)
	for {
		users, err := fs.GetUsers()
		if err != nil {
			log.Warn("read for search: ", err)
		}
		for _, u := range users {
			fs.readUserForSearch(u.ID)
		}
		time.Sleep(readPass)
	}
}

func (fs *FileSystemStorage) readUserForSearch(uid string) {
	tree, err := fs.GetCachedTree(uid)
	if err != nil {
		return // no sync 1.5 tree: nothing to read
	}
	var known map[string]string
	if err := getJSON("/known", url.Values{"user": {uid}}, &known); err != nil {
		log.Warn("read for search: ", err)
		return
	}

	skipped, err := fs.IndexingSkipped(uid)
	if err != nil {
		log.Warn("read for search: which folders to read: ", err)
		return
	}
	skip := map[string]bool{}
	for _, id := range skipped {
		skip[id] = true
	}

	ids := []string{}
	var changed []*models.HashDoc
	for _, d := range tree.Docs {
		meta := d.MetadataFile
		if meta.CollectionType != common.DocumentType || meta.Deleted || meta.Parent == "trash" {
			continue
		}
		// left out of ids too, so whatever was indexed from it is pruned
		if inSkippedFolder(d, skip) {
			continue
		}
		ids = append(ids, d.EntryName)
		if known[d.EntryName] != d.Hash {
			changed = append(changed, d)
		}
	}

	// documents gone from the tablet, in its trash or in a skipped folder, leave the index
	if body, err := json.Marshal(ids); err == nil {
		if err := docs.Post("/prune", url.Values{"user": {uid}}, "application/json", body); err != nil {
			log.Warn("read for search: ", err)
		}
	}

	sort.Slice(changed, func(i, j int) bool {
		return changed[i].MetadataFile.LastModified > changed[j].MetadataFile.LastModified
	})
	for _, d := range changed {
		archive, err := fs.rmdocBytes(uid, d.EntryName)
		if err != nil {
			log.Warnf("read for search: cannot export %s: %v", d.EntryName, err)
			continue
		}
		q := url.Values{
			"user":    {uid},
			"doc":     {d.EntryName},
			"version": {d.Hash},
			"name":    {d.MetadataFile.DocumentName},
		}
		if err := docs.Post("/doc", q, "application/zip", archive); err != nil {
			log.Warn("read for search: ", err)
			return
		}
		waitWhileReading()
	}
}

func (fs *FileSystemStorage) rmdocBytes(uid, docid string) ([]byte, error) {
	r, err := fs.ExportRmDoc(uid, docid)
	if err != nil {
		return nil, err
	}
	defer r.Close()
	return io.ReadAll(r)
}

// waitWhileReading waits while the service reads, so documents go one at a time and its
// queue never holds every document at once.
func waitWhileReading() {
	deadline := time.Now().Add(3 * time.Hour)
	for time.Now().Before(deadline) {
		var status struct {
			Running interface{}   `json:"running"`
			Queue   []interface{} `json:"queue"`
		}
		if err := getJSON("/status", nil, &status); err != nil {
			return
		}
		if status.Running == nil && len(status.Queue) == 0 {
			return
		}
		time.Sleep(10 * time.Second)
	}
}

func getJSON(path string, q url.Values, v interface{}) error {
	resp, err := docs.Get(path, q)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode != 200 {
		return &url.Error{Op: "GET", URL: docs.URL + path, Err: io.ErrUnexpectedEOF}
	}
	return json.NewDecoder(resp.Body).Decode(v)
}
