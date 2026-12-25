// Ses kaydı çalışanı: yalnız kayıt düğmesi mikrofonu açtığında yüklenir, ham örnekleri sayfaya verir.
class VoxRecorder extends AudioWorkletProcessor {
  process(inputs) {
    const channel = inputs[0]?.[0];
    if (channel) this.port.postMessage(channel.slice(0));
    return true;
  }
}
registerProcessor("vox-recorder", VoxRecorder);
