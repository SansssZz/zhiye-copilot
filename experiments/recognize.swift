import Foundation
import Vision
import ImageIO

let raw = FileHandle.standardInput.readDataToEndOfFile()
guard let src = CGImageSourceCreateWithData(raw as CFData, nil),
      let info = CGImageSourceCopyPropertiesAtIndex(src,0,nil) as? [CFString:Any],
      let width = info[kCGImagePropertyPixelWidth] as? Int,
      let height = info[kCGImagePropertyPixelHeight] as? Int,
      width > 0, height > 0, width <= 20000000 / height else {exit(2)}
let job = VNRecognizeTextRequest()
job.recognitionLevel = .accurate
job.recognitionLanguages = ["zh-Hans","en-US"]
job.usesLanguageCorrection = true
do {
  try VNImageRequestHandler(data:raw,options:[:]).perform([job])
  for item in job.results ?? [] {
    if let top = item.topCandidates(1).first { print(top.string) }
  }
} catch { exit(3) }
