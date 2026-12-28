// The stand-in for the service of a Mullvad server in tools/vpntest.py: gRPC over HTTP/2, with the HTTP/2 of Go's own library, which is strict.
// daita-service ADDRESS COMMAND...: the command gets the question on its standard input; what it prints is the answer, and if it fails, the answer is a refusal.
package main

import (
	"bytes"
	"encoding/binary"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
)

func main() {
	answer := func(w http.ResponseWriter, r *http.Request) {
		question, err := io.ReadAll(r.Body)
		if err != nil || r.ProtoMajor != 2 || r.Method != "POST" || r.URL.Path != "/ephemeralpeer.EphemeralPeer/RegisterPeerV1" || r.Header.Get("Content-Type") != "application/grpc" ||
			r.Header.Get("Te") != "trailers" || len(question) < 5 || question[0] != 0 || int(binary.BigEndian.Uint32(question[1:])) != len(question)-5 {
			fmt.Fprintln(os.Stderr, "daita-service: a bad question", err, r.Proto, r.Method, r.URL, r.Header, question)
			w.WriteHeader(400)
			return
		}
		w.Header().Set("Content-Type", "application/grpc")
		w.Header().Set("Trailer", "Grpc-Status, Grpc-Message")
		c := exec.Command(os.Args[2], os.Args[3:]...)
		c.Stdin = bytes.NewReader(question[5:])
		c.Stderr = os.Stderr
		out, err := c.Output()
		if err != nil {
			w.Header().Set("Grpc-Status", "9")
			w.Header().Set("Grpc-Message", "no")
			return
		}
		w.Write(binary.BigEndian.AppendUint32([]byte{0}, uint32(len(out))))
		w.Write(out)
		w.Header().Set("Grpc-Status", "0")
	}
	p := new(http.Protocols)
	p.SetUnencryptedHTTP2(true)
	fmt.Fprintln(os.Stderr, (&http.Server{Addr: os.Args[1], Handler: http.HandlerFunc(answer), Protocols: p}).ListenAndServe())
	os.Exit(1)
}
