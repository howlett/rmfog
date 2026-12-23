package fs

import (
	"archive/zip"
	"bytes"
	"encoding/json"
	"io"
	"os"
	"path"
	"strings"
	"testing"

	"github.com/ddvk/rmfakecloud/internal/config"
)

// A rename keeps the folder, and the stored index has every file's real size, also when
// the cached sizes are old.
func TestRenameKeepsSizes(t *testing.T) {
	const uid = "test"
	fs := NewStorage(&config.Config{DataDir: t.TempDir()})
	if err := os.MkdirAll(fs.getUserBlobPath(uid), 0700); err != nil {
		t.Fatal(err)
	}
	folder, err := fs.CreateBlobFolder(uid, "Work", "")
	if err != nil {
		t.Fatal(err)
	}
	doc, err := fs.CreateBlobDocument(uid, "old.pdf", folder.ID, strings.NewReader("dummy"))
	if err != nil {
		t.Fatal(err)
	}

	tree, err := fs.GetCachedTree(uid)
	if err != nil {
		t.Fatal(err)
	}
	cached, err := tree.FindDoc(doc.ID)
	if err != nil {
		t.Fatal(err)
	}
	for _, f := range cached.Files {
		f.Size = 1
	}
	if err := fs.SaveCachedTree(uid, tree); err != nil {
		t.Fatal(err)
	}

	if err := fs.UpdateBlobDocument(uid, doc.ID, "a much longer name", folder.ID); err != nil {
		t.Fatal(err)
	}

	// read it back from the blobs alone, as the tablet does
	if err := os.Remove(path.Join(fs.getUserPath(uid), cachedTreeName)); err != nil {
		t.Fatal(err)
	}
	tree, err = fs.GetCachedTree(uid)
	if err != nil {
		t.Fatal(err)
	}
	got, err := tree.FindDoc(doc.ID)
	if err != nil {
		t.Fatal(err)
	}
	if got.DocumentName != "a much longer name" || got.Parent != folder.ID {
		t.Errorf("name %q, parent %q", got.DocumentName, got.Parent)
	}
	if len(got.Files) < 3 {
		t.Errorf("only %d files", len(got.Files))
	}
	for _, f := range got.Files {
		r, err := fs.BlobStorage(uid).GetReader(f.Hash)
		if err != nil {
			t.Fatal(err)
		}
		n, _ := io.Copy(io.Discard, r)
		r.Close()
		if n != f.Size {
			t.Errorf("%s: %d bytes, the index says %d", f.EntryName, n, f.Size)
		}
	}
}

func TestRenameMissing(t *testing.T) {
	const uid = "test"
	fs := NewStorage(&config.Config{DataDir: t.TempDir()})
	if err := os.MkdirAll(fs.getUserBlobPath(uid), 0700); err != nil {
		t.Fatal(err)
	}
	if err := fs.UpdateBlobDocument(uid, "nothing", "name", ""); err == nil {
		t.Error("renamed a document that is not there")
	}
}

// uploadWithMetadata stores a document whose metadata file is exactly this.
func uploadWithMetadata(t *testing.T, fs *FileSystemStorage, uid, metadata string) string {
	t.Helper()
	if err := os.MkdirAll(fs.getUserBlobPath(uid), 0700); err != nil {
		t.Fatal(err)
	}
	const id = "11111111-2222-3333-4444-555555555555"
	var archive bytes.Buffer
	zw := zip.NewWriter(&archive)
	for name, body := range map[string]string{
		id + ".metadata": metadata,
		id + ".content":  `{"fileType":"notebook"}`,
	} {
		w, err := zw.Create(name)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := w.Write([]byte(body)); err != nil {
			t.Fatal(err)
		}
	}
	if err := zw.Close(); err != nil {
		t.Fatal(err)
	}
	doc, err := fs.CreateBlobDocument(uid, "old.rmdoc", "", &archive)
	if err != nil {
		t.Fatal(err)
	}
	return doc.ID
}

func storedMetadata(t *testing.T, fs *FileSystemStorage, uid, docID string) map[string]json.RawMessage {
	t.Helper()
	if err := os.Remove(path.Join(fs.getUserPath(uid), cachedTreeName)); err != nil {
		t.Fatal(err)
	}
	tree, err := fs.GetCachedTree(uid)
	if err != nil {
		t.Fatal(err)
	}
	doc, err := tree.FindDoc(docID)
	if err != nil {
		t.Fatal(err)
	}
	for _, f := range doc.Files {
		if !f.IsMetadata() {
			continue
		}
		r, err := fs.BlobStorage(uid).GetReader(f.Hash)
		if err != nil {
			t.Fatal(err)
		}
		defer r.Close()
		fields := map[string]json.RawMessage{}
		if err := json.NewDecoder(r).Decode(&fields); err != nil {
			t.Fatal(err)
		}
		return fields
	}
	t.Fatal("no metadata")
	return nil
}

// A rename, twice, changes the name and the version and nothing else: fields the server
// does not know stay as the tablet wrote them, and none are added.
func TestRenameKeepsOtherMetadata(t *testing.T) {
	const uid = "test"
	fs := NewStorage(&config.Config{DataDir: t.TempDir()})
	id := uploadWithMetadata(t, fs, uid, `{"visibleName":"old","type":"DocumentType","parent":"",`+
		`"version":4,"lastModified":"1700000000000","lastOpenedPage":7,"pinned":true,`+
		`"new":false,"source":"somewhere","big":12345678901234567890,"nested":{"a":[1,null]}}`)

	for _, name := range []string{"first", `<b> & "quotes" é`} {
		if err := fs.UpdateBlobDocument(uid, id, name, ""); err != nil {
			t.Fatal(err)
		}
	}
	got := storedMetadata(t, fs, uid, id)
	var name string
	if err := json.Unmarshal(got["visibleName"], &name); err != nil || name != `<b> & "quotes" é` {
		t.Errorf("name %q, %v", name, err)
	}
	delete(got, "visibleName")
	want := map[string]string{"type": `"DocumentType"`, "parent": `""`, "version": "6",
		"lastModified": `"1700000000000"`, "lastOpenedPage": "7", "pinned": "true", "new": "false",
		"source": `"somewhere"`, "big": "12345678901234567890", "nested": `{"a":[1,null]}`}
	for k, v := range want {
		if string(got[k]) != v {
			t.Errorf("%s: %s, not %s", k, got[k], v)
		}
	}
	if len(got) != len(want) {
		t.Errorf("%d fields, not %d: %s", len(got), len(want), got)
	}
}

// Metadata that cannot be read is left alone, not replaced.
func TestRenameUnreadableMetadata(t *testing.T) {
	const uid = "test"
	fs := NewStorage(&config.Config{DataDir: t.TempDir()})
	id := uploadWithMetadata(t, fs, uid, `{"visibleName":"old","type":"DocumentType"}`)
	tree, err := fs.GetCachedTree(uid)
	if err != nil {
		t.Fatal(err)
	}
	doc, err := tree.FindDoc(id)
	if err != nil {
		t.Fatal(err)
	}
	before, _, err := fs.BlobStorage(uid).GetRootIndex()
	if err != nil {
		t.Fatal(err)
	}
	for _, f := range doc.Files {
		if f.IsMetadata() {
			if err := os.WriteFile(path.Join(fs.getUserBlobPath(uid), f.Hash), []byte("not json"), 0600); err != nil {
				t.Fatal(err)
			}
		}
	}
	if err := fs.UpdateBlobDocument(uid, id, "new", ""); err == nil {
		t.Error("renamed it")
	}
	if after, _, _ := fs.BlobStorage(uid).GetRootIndex(); after != before {
		t.Error("the tree changed")
	}
}
