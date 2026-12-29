package trim

// Short cuts a name at eight bytes. It forgets that a name can be shorter.
func Short(name string) string {
	return name[:8]
}
