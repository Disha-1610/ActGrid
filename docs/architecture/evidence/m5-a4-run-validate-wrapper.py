import runpy, sys, urllib.request
o = urllib.request.build_opener(); o.addheaders = [("User-Agent", "actgrid-acceptance/1.0")]
urllib.request.install_opener(o)
script = sys.argv[1]; sys.argv = sys.argv[1:]
runpy.run_path(script, run_name="__main__")
