[English](../01-background-related-work.md) | **Tiếng Việt**

# 01 · Bối cảnh & nghiên cứu liên quan

> **Trích dẫn.** Một tài liệu tham khảo được trích bằng khóa của nó trong ngoặc vuông, ví dụ [basiri2016chaos]. Mỗi khóa có một mục trong [`docs/references.bib`](../references.bib), bibliography duy nhất cho bộ tài liệu này và các báo cáo capstone. Mỗi mục đã được kiểm tra ngày 2026-12-14 (tác giả, nơi công bố, năm, DOI hoặc link; thẻ LC-002). Để thêm một tài liệu tham khảo: mở trang DOI hoặc trang của nhà xuất bản, thêm mục vào file `.bib`, trích dẫn nó ở trang tiếng Anh, rồi chạy `uv run python scripts/check_citations.py --write` và chép danh sách References mới vào trang này. `make docs-check` báo lỗi khi một trích dẫn không có mục tương ứng, khi một mục không được trích dẫn ở đâu, khi danh sách References đã cũ, hoặc khi danh sách ở trang này khác với bản tiếng Anh.

## Chaos engineering

Chaos engineering là phương pháp làm thí nghiệm trên một hệ thống để tăng niềm tin rằng nó chịu được các điều kiện bất ổn trong production [basiri2016chaos] [principles2019chaos]. Vòng lặp cốt lõi của nó là:

1. định nghĩa một **steady state** (trạng thái ổn định) đo được;
2. đặt giả thuyết rằng trạng thái đó vẫn giữ được khi một sự kiện thực tế xảy ra;
3. đưa sự kiện đó vào với **blast radius** (phạm vi ảnh hưởng) nhỏ nhất;
4. tìm cách bác bỏ giả thuyết;
5. tự động hóa thí nghiệm.

**Công cụ.** [Chaos Monkey](https://github.com/Netflix/chaosmonkey) của Netflix (tắt instance); [**Chaos Mesh**](https://chaos-mesh.org/) và [**LitmusChaos**](https://litmuschaos.io/) (dự án CNCF: lỗi pod, mạng, IO, stress, thời gian và kernel trên Kubernetes); [**Chaos Toolkit**](https://chaostoolkit.org/) (thí nghiệm khai báo với giả thuyết steady state, phương pháp và rollback, là mô hình gần nhất với định dạng spec của chúng tôi); [**Toxiproxy**](https://github.com/Shopify/toxiproxy) (TCP proxy mô phỏng điều kiện mạng); các dịch vụ cloud như [AWS Fault Injection Service](https://aws.amazon.com/fis/) và [Azure Chaos Studio](https://azure.microsoft.com/en-us/products/chaos-studio).

**Những gì chúng không làm được với việc phục vụ LLM.** Các công cụ này hoạt động ở mức container, hệ điều hành và mạng, và coi engine suy luận là một hộp đen. Chúng không có khái niệm KV block, mục prefix cache, weight shard hay all-reduce của tensor parallel, và các probe của chúng kiểm tra tính sẵn sàng và độ trễ, không kiểm tra *tính đúng của văn bản được sinh ra*.

Một nhóm công cụ mới hơn áp dụng ý tưởng chaos cho **ứng dụng và agent dùng LLM**: gây timeout API, giới hạn tần suất hoặc phản hồi sai định dạng ở phía client. Chúng kiểm tra cách *ứng dụng* xử lý một API mô hình hoạt động sai, không kiểm tra cách *hệ thống phục vụ* hỏng.

## Hỏng dữ liệu im lặng (SDC) trong phần cứng

- "Cores that don't count" của Google [hochschild2021cores] mô tả những lõi CPU thất thường cho ra kết quả sai mà không báo lỗi.
- Meta báo cáo rằng SDC xuất hiện ở quy mô cả đội máy và cần cơ chế phát hiện riêng [dixit2021sdc] [dixit2022detecting].
- Báo cáo Llama 3 [grattafiori2024llama3] quy khoảng 78 % số lần gián đoạn bất ngờ trong quá trình pre-training cho các vấn đề phần cứng đã xác nhận hoặc bị nghi ngờ, và liệt kê hỏng dữ liệu im lặng trong số các nguyên nhân (6 lần gián đoạn, 1,4 %).
- GPUHammer [lin2025gpuhammer] là tấn công Rowhammer đầu tiên trên GPU NVIDIA dùng bộ nhớ GDDR6 (một chiếc A6000). Nó gây ra tới 8 lần lật bit và cho thấy những lần lật bit như vậy có thể làm độ chính xác của mô hình ML giảm tới 80 %. Điều này là động lực cho các mô hình lỗi lật bit trên trạng thái mô hình.
- Ma và cộng sự [ma2025sdcllm] so sánh việc *huấn luyện* LLM trên các node khỏe mạnh và trên các node production có SDC thật. SDC có thể đẩy mô hình tới một điểm tối ưu khác và gây ra các đỉnh loss. Chúng tôi tập trung vào việc *phục vụ*.
- [NVIDIA DCGM](https://developer.nvidia.com/dcgm) cung cấp kiểm tra sức khỏe và chẩn đoán (lỗi XID, bộ đếm ECC). Chúng bắt được các lỗi phần cứng có báo cáo, không bắt được kết quả sai im lặng.

## Fault injection cho deep learning

Fault injection là kỹ thuật cố ý đưa lỗi vào hệ thống để nghiên cứu cách hệ thống phản ứng.

| Công cụ | Mức | Cách dùng điển hình |
|---|---|---|
| PyTorchFI [mahmoud2020pytorchfi] | nhiễu loạn neuron và trọng số PyTorch lúc chạy | nghiên cứu khả năng chịu lỗi của DNN |
| TensorFI [chen2020tensorfi] | toán tử trong đồ thị TensorFlow | nghiên cứu khả năng chịu lỗi |
| NVBitFI [tsai2021nvbitfi] | mức lệnh GPU qua binary instrumentation | tính dễ tổn thương ở mức kiến trúc |
| GoldenEye [mahmoud2022goldeneye] | định dạng số trong bộ tăng tốc DNN | khả năng chịu lỗi của định dạng số |
| Li và cộng sự [li2017dnnerror] | sự lan truyền lỗi trong bộ tăng tốc DNN | phân tích nền tảng |

Đây là các **bộ khung nghiên cứu offline**. Chúng chạy một mô hình trong một tiến trình và đo độ chính xác. Chúng không nhắm tới các cấu trúc phục vụ LLM (KV cache phân trang, prefix cache dùng chung, continuous batching, collective của TP), không chạy trên một server thật đang chịu tải, và không tích hợp với công cụ vận hành (metric, cảnh báo, dashboard).

## Bên trong hệ thống phục vụ LLM: những gì quan trọng với việc gây lỗi

- **PagedAttention / vLLM** [kwon2023pagedattention]. KV cache được chia thành các block kích thước cố định, được đánh chỉ số bởi block table riêng của từng request. Lỗi có thể nhắm tới từng block, từng layer và tensor K/V cụ thể.
- **Automatic prefix caching** (vLLM) và **RadixAttention** (SGLang [zheng2024sglang]). Các prefix giống hệt nhau dùng chung KV block giữa các request. Vì vậy một block dùng chung bị hỏng có thể ảnh hưởng tới nhiều request, cho tới khi nó bị đẩy khỏi cache hoặc cache bị reset. vLLM cũng hỗ trợ `cache_salt` theo từng request để tách riêng việc dùng chung cache. Chúng tôi dùng nó để ép một lần tính toán *mới* cho các canary so sánh (differential).
- **Tensor parallelism** (Megatron-LM [shoeybi2019megatron]). Mỗi layer thực hiện all-reduce giữa các GPU, nên một rank chậm hoặc lỗi sẽ làm chậm hoặc làm hỏng tất cả.
- **CUDA graph.** vLLM ghi các bước decode thành CUDA graph. Các hook Python bên trong forward pass không chạy khi graph được phát lại, điều này giới hạn *chỗ* có thể gây lỗi (xem tài liệu kiến trúc).
- **Khả năng chịu lỗi trong phục vụ LLM.** DéjàVu [strati2024dejavu] stream và nhân bản KV cache để phục hồi nhanh sau sự cố. Nó giải quyết các lỗi *fail-stop* (dừng hẳn), còn chúng tôi giải quyết các lỗi *im lặng*.

## Lỗi trong KV cache dùng chung: công trình gần nhất

Hai hướng nghiên cứu năm 2026 khảo sát đúng các cấu trúc mà chúng tôi nhắm tới.

- **Lật bit trong các prefix block dùng chung.** Yamamoto và Matsuura [yamamoto2026bitflip] lật bit bằng phần mềm trong các block của prefix cache của vLLM. Họ báo cáo rằng 13 trong 16 vị trí bit của BF16 cho ra output mạch lạc nhưng đã bị thay đổi ("silent divergence", lệch hướng im lặng), rằng chỉ những request dùng chung prefix bị hỏng mới bị ảnh hưởng, và rằng thiệt hại tiếp tục tăng chừng nào block còn nằm trong cache. Để đối phó, họ kiểm tra checksum của từng prefix block lúc lập lịch. Bản mở rộng [yamamoto2026taskfailures] đo thiệt hại ở mức tác vụ trên Qwen3-8B và kết luận rằng các phản hồi bị ảnh hưởng trông giống lỗi thông thường, nên cần phát hiện lật bit bằng cách kiểm tra các block trong cache thay vì giám sát output.
- **Hỏng block table.** BlockJack [wang2026blockjack] làm hỏng các mục trong block table thay vì nội dung KV, khiến một request đọc KV block của một tenant khác. Điều này làm lộ ngữ cảnh của nạn nhân hoặc lái câu trả lời của nạn nhân. Các tác giả chứng minh tính khả thi vật lý bằng Rowhammer và cho biết vLLM đã xác nhận vấn đề.

**Ý nghĩa với LLM-Chaos.** Các bài báo này xác nhận kịch bản động lực của chúng tôi: hỏng prefix cache là im lặng, có chọn lọc và kéo dài. Chúng cũng cho chúng tôi các mô hình lỗi để tái hiện (`model.prefix_cache_corrupt`, và một biến thể trên block table như một lỗi mới có thể có). Đây là các *nghiên cứu* về bảo mật và độ tin cậy. Chúng không cung cấp một injector dùng lại được với TTL lease, hoàn tác chính xác và lab guard, không bao phủ các tầng lỗi khác, và không so sánh việc phát hiện liên tục dưới tải với giám sát truyền thống. Kết luận của họ rằng giám sát output là một bộ phát hiện yếu thách thức trực tiếp đóng góp C2, nên phần đánh giá cần đưa một bộ phát hiện dựa trên checksum block làm baseline thay vì bỏ qua nó. Đây là quyết định mở OD-09 trong [12-risks.md](../12-risks.md).

## Tính không tất định của suy luận LLM

Ngay cả ở temperature 0, output của LLM vẫn có thể thay đổi theo kích thước batch và tải đồng thời, vì các GPU kernel không bất biến theo batch [he2025nondeterminism]. Điều này ảnh hưởng trực tiếp tới thiết kế canary. Một phép kiểm tra ngây thơ kiểu "cùng prompt → cùng câu trả lời" sẽ gây báo động giả khi có tải. Cách chúng tôi xử lý là chọn probe có biên độ cao (high-margin), hiệu chỉnh dưới tải, và dải dung sai trên logprob ([05-canary-detection.md](05-canary-detection.md)).

## Giám sát hệ thống phục vụ LLM hiện nay

Giám sát production điển hình kết hợp metric của engine (endpoint Prometheus của vLLM: độ dài hàng đợi, mức dùng KV, histogram độ trễ), telemetry GPU (DCGM exporter), metric của gateway (mã trạng thái, độ trễ) và các đánh giá chất lượng output của ứng dụng, chạy offline hoặc định kỳ. Không thành phần nào trong số này là một *tín hiệu đúng/sai liên tục ở mức hạ tầng*, gắn với hệ thống phục vụ và có thể khoanh vùng một replica hoặc một cache đang hỏng.

## Phân tích khoảng trống

| Khả năng | Chaos Mesh / Litmus | Chaos Toolkit | Toxiproxy | PyTorchFI / NVBitFI | DCGM diag | **LLM-Chaos** |
|---|---|---|---|---|---|---|
| Lỗi hạ tầng (pod, tiến trình, mạng) | ✅ | ✅ (driver) | chỉ mạng | ❌ | ❌ | ✅ |
| Lỗi trạng thái mô hình trong engine (trọng số, KV, prefix cache) | ❌ | ❌ | ❌ | một phần (trọng số/neuron, offline) | ❌ | ✅ |
| Hiểu cấu trúc phục vụ LLM (block, dùng chung prefix, TP) | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ |
| Phát hiện output sai *im lặng* | ❌ | ❌ | ❌ | chỉ độ chính xác offline | chỉ test phần cứng | ✅ (canary) |
| Chạy trên server thật đang chịu tải | ✅ | ✅ | ✅ | ❌ | chế độ bảo trì | ✅ |
| Tích hợp vận hành (Prometheus, Grafana, cảnh báo) | ✅ | một phần | ❌ | ❌ | ✅ (metric) | ✅ |
| Thí nghiệm khai báo, tái lập được | ✅ | ✅ | ❌ | script | ❌ | ✅ |

Các nghiên cứu về KV dùng chung ở mục trước không phải là công cụ, nên không có cột riêng. Code gây lỗi của họ hiểu prefix cache và block table của vLLM, nhưng được viết cho từng nghiên cứu một.

## Đóng góp của chúng tôi

- **C1, thư viện lỗi hiểu LLM.** Fault injection có thể đảo ngược, có seed, được bảo vệ bằng TTL bên trong một engine suy luận production, bao phủ trọng số, KV cache phân trang, *prefix cache dùng chung* và truyền thông TP, cùng các lỗi hạ tầng, GPU và API sau một giao thức chung (FCP).
- **C2, phát hiện canary ở mức nội dung.** Năm loại probe, trong đó có probe *prefix-cache differential* (cache hit so với cache miss bị ép bằng `cache_salt`) và một bộ dựng golden set có biên độ cao, chống chịu được tính không tất định của suy luận.
- **C3, nghiên cứu thực nghiệm.** Lỗi nào ồn ào và lỗi nào im lặng, canary phát hiện chúng tốt thế nào so với giám sát truyền thống, và với chi phí bao nhiêu (RQ1–RQ3).
- **C4, công cụ mã nguồn mở.** CLI, spec thí nghiệm, dashboard và báo cáo mà một đội SRE có thể áp dụng.

## References

<!-- references:start (generated from docs/references.bib by `uv run python scripts/check_citations.py --write`; do not edit by hand) -->

- **[basiri2016chaos]** Basiri et al. Chaos Engineering. *IEEE Software 33(3), pp. 35–41*, 2016. [doi:10.1109/MS.2016.60](https://doi.org/10.1109/MS.2016.60)
- **[chen2020tensorfi]** Chen et al. TensorFI: A Flexible Fault Injection Framework for TensorFlow Applications. *2020 IEEE 31st International Symposium on Software Reliability Engineering (ISSRE), pp. 426–435*, 2020. [doi:10.1109/ISSRE5003.2020.00047](https://doi.org/10.1109/ISSRE5003.2020.00047)
- **[dixit2021sdc]** Dixit et al. Silent Data Corruptions at Scale. *arXiv preprint arXiv:2102.11245*, 2021. [doi:10.48550/arXiv.2102.11245](https://doi.org/10.48550/arXiv.2102.11245)
- **[dixit2022detecting]** Dixit et al. Detecting Silent Data Corruptions in the Wild. *arXiv preprint arXiv:2203.08989*, 2022. [doi:10.48550/arXiv.2203.08989](https://doi.org/10.48550/arXiv.2203.08989)
- **[grattafiori2024llama3]** Grattafiori et al. The Llama 3 Herd of Models. *arXiv preprint arXiv:2407.21783 (Llama Team, AI @ Meta)*, 2024. [doi:10.48550/arXiv.2407.21783](https://doi.org/10.48550/arXiv.2407.21783)
- **[he2025nondeterminism]** He and Thinking Machines Lab. Defeating Nondeterminism in LLM Inference. *Thinking Machines Lab: Connectionism (blog), 10 September 2025*, 2025. [doi:10.64434/tml.20250910](https://doi.org/10.64434/tml.20250910) · <https://thinkingmachines.ai/blog/defeating-nondeterminism-in-llm-inference/>
- **[hochschild2021cores]** Hochschild et al. Cores that don't count. *Proceedings of the Workshop on Hot Topics in Operating Systems (HotOS '21), pp. 9–16*, 2021. [doi:10.1145/3458336.3465297](https://doi.org/10.1145/3458336.3465297)
- **[kwon2023pagedattention]** Kwon et al. Efficient Memory Management for Large Language Model Serving with PagedAttention. *Proceedings of the 29th Symposium on Operating Systems Principles (SOSP '23), pp. 611–626*, 2023. [doi:10.1145/3600006.3613165](https://doi.org/10.1145/3600006.3613165)
- **[li2017dnnerror]** Li et al. Understanding Error Propagation in Deep Learning Neural Network (DNN) Accelerators and Applications. *Proceedings of the International Conference for High Performance Computing, Networking, Storage and Analysis (SC '17)*, 2017. [doi:10.1145/3126908.3126964](https://doi.org/10.1145/3126908.3126964)
- **[lin2025gpuhammer]** Lin et al. GPUHammer: Rowhammer Attacks on GPU Memories are Practical. *34th USENIX Security Symposium (USENIX Security 25)*, 2025. <https://www.usenix.org/conference/usenixsecurity25/presentation/lin-shaopeng>
- **[ma2025sdcllm]** Ma et al. Understanding Silent Data Corruption in LLM Training. *Proceedings of the 63rd Annual Meeting of the Association for Computational Linguistics (Volume 1: Long Papers), pp. 20372–20394*, 2025. [doi:10.18653/v1/2025.acl-long.996](https://doi.org/10.18653/v1/2025.acl-long.996)
- **[mahmoud2020pytorchfi]** Mahmoud et al. PyTorchFI: A Runtime Perturbation Tool for DNNs. *2020 50th Annual IEEE/IFIP International Conference on Dependable Systems and Networks Workshops (DSN-W), pp. 25–31*, 2020. [doi:10.1109/DSN-W50199.2020.00014](https://doi.org/10.1109/DSN-W50199.2020.00014)
- **[mahmoud2022goldeneye]** Mahmoud et al. GoldenEye: A Platform for Evaluating Emerging Numerical Data Formats in DNN Accelerators. *2022 52nd Annual IEEE/IFIP International Conference on Dependable Systems and Networks (DSN), pp. 206–214*, 2022. [doi:10.1109/DSN53405.2022.00031](https://doi.org/10.1109/DSN53405.2022.00031)
- **[principles2019chaos]** Principles of Chaos Engineering authors. Principles of Chaos Engineering. *Web page, last updated March 2019*, 2019. <https://principlesofchaos.org/>
- **[shoeybi2019megatron]** Shoeybi et al. Megatron-LM: Training Multi-Billion Parameter Language Models Using Model Parallelism. *arXiv preprint arXiv:1909.08053*, 2019. [doi:10.48550/arXiv.1909.08053](https://doi.org/10.48550/arXiv.1909.08053)
- **[strati2024dejavu]** Strati et al. DéjàVu: KV-cache Streaming for Fast, Fault-tolerant Generative LLM Serving. *Proceedings of the 41st International Conference on Machine Learning (ICML 2024), PMLR 235, pp. 46745–46771*, 2024. <https://proceedings.mlr.press/v235/strati24a.html>
- **[tsai2021nvbitfi]** Tsai et al. NVBitFI: Dynamic Fault Injection for GPUs. *2021 51st Annual IEEE/IFIP International Conference on Dependable Systems and Networks (DSN), pp. 284–291*, 2021. [doi:10.1109/DSN48987.2021.00041](https://doi.org/10.1109/DSN48987.2021.00041)
- **[wang2026blockjack]** Wang et al. BlockJack: Cross-Tenant Redirection Fault Attacks on Paged KV Cache Address Translation in LLM Serving. *arXiv preprint arXiv:2611.25945*, 2026. [doi:10.48550/arXiv.2611.25945](https://doi.org/10.48550/arXiv.2611.25945)
- **[yamamoto2026bitflip]** Yamamoto and Matsuura. Bit-Flip Vulnerability of Shared KV-Cache Blocks in LLM Serving Systems. *Proceedings of the 23rd International Conference on Security and Cryptography (SECRYPT 2026), Vol. 1, pp. 736–747*, 2026. [doi:10.5220/0015138800004103](https://doi.org/10.5220/0015138800004103)
- **[yamamoto2026taskfailures]** Yamamoto and Matsuura. From Token Changes to Task Failures: Bit Flips in a Shared KV-Cache Block. *arXiv preprint arXiv:2611.22243 (extended version of the SECRYPT 2026 paper)*, 2026. [doi:10.48550/arXiv.2611.22243](https://doi.org/10.48550/arXiv.2611.22243)
- **[zheng2024sglang]** Zheng et al. SGLang: Efficient Execution of Structured Language Model Programs. *Advances in Neural Information Processing Systems 37 (NeurIPS 2024), pp. 62557–62583*, 2024. [doi:10.52202/079017-2000](https://doi.org/10.52202/079017-2000)

<!-- references:end -->
